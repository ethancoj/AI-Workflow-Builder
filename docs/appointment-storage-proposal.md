# Supabase appointment storage proposal

**For Ethan's review before any schema change.** No migration is included. The current Appointment node uses SQLite for a shared test calendar per merchant. No customer delivery or live calendar synchronization is implied.

## Decisions for the first shared demo

1. Keep the SQLite path for offline demonstrations. Add a Supabase adapter only after approval. Do not dual-write during booking.
2. Use one calendar per merchant across all workflows, with separate test and live environments. There is no staff assignment in this version. A single time range cannot serve two customers on the same calendar.
3. Keep the current API contract. Only the server performs booking mutations. The builder does not need direct table access. The proposed live path requires a trusted published workflow and verified channel identity.

## Proposed relations

Use an unexposed schema such as `appointment_private`. Verify the deployed type of `public.merchants.id` before migration. The repository associates it with the Supabase Auth user ID. The following design assumes UUIDs. Every child carries the merchant and environment of its parent. Use composite foreign keys to prevent cross-merchant and test-to-live links.

| Relation | Columns and constraints | Purpose |
|---|---|---|
| calendars | id uuid PK, merchant_id FK, environment test/live, timezone text, version bigint. Unique (merchant_id, environment). | Lock target and calendar scope. Default Asia/Kuala_Lumpur. |
| reservations | id uuid PK, calendar_id FK, reference text unique when present, customer_key text, workflow_revision text, service text, area text, starts_at and ends_at timestamptz, state text, hold_until timestamptz, rules_snapshot jsonb, version bigint, created_at and updated_at timestamptz. | One row per held or confirmed visit, including cancelled and expired history. Require end after start. An active hold needs an expiry. Confirmed visits need a reference. |
| sessions | id uuid PK, calendar_id FK, channel text, customer_key text, workflow_revision text, ticket_digest unique, context jsonb, reservation_id nullable FK, expires_at timestamptz. | Replaces transient chat, handoff and editing tickets. Keep structured facts and option IDs. Never persist raw bearer tokens. Separate test conversations by session ID. |
| events | id uuid PK, calendar_id FK, reservation_id FK, version bigint, actor_kind, action, before_slot and after_slot jsonb, created_at timestamptz. Unique (reservation_id, version). | Append a record for hold, swap, confirm, expire, move or cancel. |
| inbound_receipts | calendar_id FK, channel, message_id, processed_at, result_id. Unique (calendar_id, channel, message_id). | Deduplicate WhatsApp retries. For a web client use a client-generated turn ID, stable across retries. |

Index active visits on (calendar_id, starts_at), holds on (calendar_id, hold_until), and sessions on expires_at. Past visits remain confirmed in storage. Derive the display status from the local start time. Never use a booking reference alone as proof of customer identity in live traffic.

## Transaction contract

Implement each mutation as one database transaction using a narrowly scoped backend RPC or a server database connection. Separate HTTP reads and writes cannot enforce the lock. The browser must never possess a service key.

1. Derive the merchant from the authenticated session or verified WhatsApp mapping. Obtain the calendar row lock with SELECT FOR UPDATE. For first use, create the calendar with a unique constraint and retry the lookup after a concurrent insert.
2. Check the idempotency key. On a duplicate return the recorded outcome without booking twice. Expire elapsed holds using database time. Require a current ticket and expected reservation version.
3. Recheck the service, area, opening hours, local blackout dates, capacity, duration and buffer. Compare half-open ranges [start,end). A 30-minute buffer means a visit ending at 10:00 allows the next start at 10:30. Count active holds and confirmations once on the local business day. Exclude the original reservation during a move. Preserve the existing rules snapshot for confirmed visits.
4. A suggestion is read-only. A hold creates one reservation. A swap updates it only after the new slot passes all checks and keeps the original expiry. Confirmation converts the same row. Rescheduling increments the version. Cancellation releases occupancy and keeps history. If validation fails, leave the original slot unchanged.
5. Write the event, new ticket and receipt within the transaction. Commit before responding. Expiry cleanup may run periodically, but correctness must not depend on a scheduled job.

## Access, rollout and acceptance

- Deny direct anonymous and authenticated table access. Enable RLS on all new tables and restrict RPC execution to the intended backend role. Explicitly scope every privileged query by merchant and environment. Match the existing merchant ownership model. Do not alter quote or workflow policies.
- Use synthetic data in a separate staging environment. Start with empty test calendars. Do not import local test records into live calendars. Agree on customer pseudonyms, history retention, deletion and backup ownership before storing live messages.
- Test two customers racing for a slot, an expired hold, a repeated webhook, a stale edit, a failed swap, a boundary at midnight in Malaysia and cross-merchant access denial. Verify state and events after each case.
- Roll back by pausing writes and disabling the adapter. Reconcile any accepted bookings before switching stores. Leave existing SQLite files intact. A switch back to SQLite does not transfer new Supabase records.

**Approval requested:** Is the current SQLite calendar enough for submission? If shared storage is required, confirm the staging project, owner, single-calendar model, trusted customer identifier and migration reviewer first.
