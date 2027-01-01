# Appointment integration contract

Read alongside the [test guide](appointment-test-guide.md) and [database proposal](appointment-storage-proposal.md).

| Owner | Boundary |
|---|---|
| Ethan | Workflow builder, general GPT conversation, photo quotes, channel integration and published workflow selection. |
| Ruoxu | Module 1 intent and entity extraction, appointment memory, Module 3 time resolution, availability, holds and booking edits. |

## Builder and dialogue

The minimal flow is **Start → Appointment**. A general AI Reply or photo quote may precede Appointment. Appointment is terminal. On completion the engine ends this conversation. No automatic payment step follows it.

The [fixture](../apps/api/tests/fixtures/appointment.json) is a complete version-1 workflow. Use a node with type `appointment` and a stable id. Its data contains the following fields.

| Field | Meaning |
|---|---|
| business, industry | Merchant display name and optional industry. |
| services, minutes | Comma-separated names and positive durations in matching order. |
| areas, urgent | Comma-separated service locations and urgency terms. |
| serviceNames, areaNames | Optional aliases. Example: `Subang Jaya = subang, sj`. |
| hours | Seven comma-separated entries, Monday first, each HH:MM-HH:MM or Closed. |
| blackouts, buffer, hold, cap | Comma-separated ISO dates, travel gap in minutes, hold lifetime in minutes, and maximum daily visits. |

The builder supplies the current graph. The backend validates the node and binds the session to the merchant and configuration. Restart the conversation after editing the canvas. The AI handoff uses a server-side ticket for known facts. A greeting or price question cannot authorize a booking. A quote escalation can end the flow before Appointment.

## HTTP contract in the current builder

Use `Authorization: Bearer <Supabase access token>` on both endpoints. The backend obtains the merchant identity. Never send a merchant ID as an authorization decision.

**POST /api/runtime/test** takes form fields `flow_json` (serialized workflow), `text` (up to 2,000 characters), optional `state_json` (serialized prior state) and optional `image` for the quote node. Send text or an image. Start without state. Send the last returned state unchanged on the next turn, one request at a time. Do not share state across users or tabs.

The response has `replies[]` with text, kind and optional quote, `state`, `trace[]` with node_id, node_type and note, plus `started`, `finished` and `needs_follow_up`. Treat state and tickets as opaque. When finished, discard the state. Trace text is diagnostic only. Do not parse it as an API contract or send it to customers.

**POST /api/runtime/appointments** takes JSON. Get reference and version from the latest list. Example payloads below use symbolic values.

| Action | Body fields | Success |
|---|---|---|
| list | action | bookings array and today |
| options | action, reference, version, day | options array. No hold is created. |
| reschedule | action, reference, version, day, start | Updated booking with incremented version |
| cancel | action, reference, version | Cancelled booking and event history |

Dates use YYYY-MM-DD and times use HH:MM in Malaysia. Booking objects include reference, version, status, service, area, date, start, end and events. On 409 refresh the list. On 401 authenticate again and check backend configuration. On 413 shorten the input. On 422 check the workflow and conversation ticket. Never blindly retry a confirmation.

## Model and channel boundaries

The optional appointment classifier uses GPT-4o-mini for unresolved intent and language. It receives a short current message and limited context flags. Filters are incomplete, so use fictional examples. Local code owns merchant facts, slot selection and writes. If cloud NLU is enabled, the appointment paraphrase step is skipped. General AI Reply and image nodes have separate provider calls and costs.

For future WhatsApp integration, Ethan's adapter should verify the inbound source, map it to a merchant and published flow revision, deduplicate message IDs and load state for that sender before invoking the runtime. Persist the returned state and relay only customer replies. Current test endpoints do not deliver WhatsApp messages. These are proposed integration steps, not an implemented webhook.
