# Who replies in the workflow?

This note describes the local branch based on 38136dc. The responsibilities below describe code paths. The team still needs to agree on final ownership for assessment.

| Component | Current behaviour | Suggested owner |
| --- | --- | --- |
| Builder canvas, Test Chat, workflow traversal | Sends the current graph and message to POST /api/runtime/test and displays replies and trace steps | Shared platform, teammate leads |
| AI Reply | The llm node uses its persona, instructions and graph history. LiveServices.reply defaults to gpt-4o-mini and allows RUNTIME_LLM_MODEL | Teammate |
| Condition | Keywords run first. Intent branches leading to Appointment try the local intent adapter. Other labels can use the team classifier | Shared routing contract |
| Photo Quote | Image assessment, pricing rubric, confidence checks and human review | Teammate, Module 2 |
| Appointment dialogue | Extract service, area, urgency and intent. Interpret incomplete replies and changes in preference. Ask for missing fields | Wang Ruoxu, Module 1 |
| Calendar and booking | Resolve time, calculate valid options, recheck availability, place or release a temporary hold and confirm test bookings | Wang Ruoxu, Module 3 |

## How turns move between nodes

- The local preview at port 18090 uses Start → Appointment by default. Choose Try AI handoff to test Start → AI Reply → Appointment. Its React components come from the team builder.
- A Condition can route the current message to Appointment in the same turn. This is the preferred route when the first message already contains a booking request.
- AI Reply → Appointment and successful Photo Quote → Appointment wait for fresh input. The server stores recognised service, area and temporal preferences separately from browser history. A rubric service type only supplies a missing service when it exactly matches one configured name, ignoring case. Price and consent never transfer.
- In Appointment the workflow stays on that node until the test booking is confirmed or released. A browser ticket points to server-side appointment state. The global graph history is separate. After completion the next message starts a fresh run.

## Example

A customer reports an air conditioner fault, gives PJ, asks for Friday morning, then says the times are too early. Module 1 identifies the task and interprets the preference change. Module 3 checks the calendar and returns later times. An explicit selection requests a hold. Only explicit confirmation records a test booking.

The local Qwen planner proposes a language and a dialogue action. Named entities, business configuration, booking state and the calendar constrain what actually happens. The trace separates the decision, the model suggestion and the final reply source. A suggestion is never sufficient to reserve a slot.

## Integration boundary

Handoff tickets expire after 30 minutes and are bound to the merchant, workflow revision and next node. They are consumed once. If more than one Appointment node is reachable, the runtime skips the handoff instead of guessing the destination. A customer can correct the area. A successful lookup does not reserve a time. The team still needs a verified quote reference if prices must carry into a later payment step.

## V6 browser check

Visit http://127.0.0.1:18090/?mode=handoff and send “boss boleh book chemical wash dekat Petaling Jaya Monday afternoon?” followed by “yes”. The observed run resolved PJ and Monday 4 January 2027, with options starting at 13:00, 13:30 and 14:00. Each visit lasted 120 minutes. The response explicitly stated that nothing was reserved. Future runs resolve Monday relative to the current Malaysian date.

The introductory question in this isolated demo uses a constrained local provider with a fixed fallback. The trace confirms the node transition, not which generated sentence was accepted. The team's ordinary AI Reply node retains its cloud implementation. The photo handoff was tested through the multipart endpoint using mocked vision results. Run python -m pytest -q tests/test_handoff.py from apps/api for the 12 synthetic handoff checks.

The isolated preview does not test real WhatsApp delivery, Supabase login or cloud AI access.

## V5 shared GPT reply interface

Module 1 produces a question plan in runtime/reply_bridge.py. After the calendar transaction closes, the engine calls the same LiveServices.reply method used by AI Reply. The provider receives a question type, language, intent and flags describing known fields. It does not receive the raw customer text, merchant catalogue, calendar, tickets or browser history on this path. This restriction applies only to Appointment. The general AI Reply node still uses its original graph history.

For greetings, service selection and missing details the provider can draft a single question. A vocabulary and field check rejects unsupported questions and falls back to the backend. Business facts, prices, suggested slots, holds, releases and confirmations remain server-written. For natural language understanding, the local planner still reads the message. This integration does not train GPT or hand calendar decisions to GPT.

The main team API defaults to rules for appointment wording. The separate local preview defaults to local inference. In apps/api/.env set APPOINTMENT_REPLY_PROVIDER to rules, local or openai. For local use the existing OpenAI-compatible llama-server on port 18085. For openai configure OPENAI_API_KEY privately and optionally RUNTIME_LLM_MODEL. Use a project test key and synthetic data. Restart the API after changing settings. An empty key, failed call or invalid draft uses backend wording. Avoid committing .env files.

Use python -m tests.probe_reply_bridge from apps/api with the local preview running. This creates a temporary test hold and releases it. It can make billable calls if you have explicitly selected openai. Offline tests in tests/test_reply_bridge.py intercept the SDK transport. A mock response or local inference does not establish cloud connectivity.

## V4 development evidence

The 12 AI-written scenarios in tests/test_free_dialogue.py check the final reply for required or excluded fragments. Before edits the rules-only path passed 1/12 and the Qwen-enabled path passed 2/12. Both passed 12/12 after development on those examples. These results measure regression behaviour only. They do not establish naturalness or real-customer accuracy.

In a separate eight-message probe following the same offer, six model suggestions matched the intended dialogue action. The application resolved all eight requests. Qwen suggested generic availability for “could we push it back a bit” and repeating the list for “let me sleep on it”. The follow-up logic moved the offered times later and paused respectively. Language choice can still vary across turns.

The full suite passed 128 tests, including a simulated AI Reply → Appointment transition. No model weights changed. To reproduce in the API environment run python -m pytest -q, python -m tests.test_free_dialogue output.json --live and python -m tests.probe_dialogue probe.json. The two live scripts expect the loopback model on port 18085 and write synthetic transcripts to the chosen paths.
