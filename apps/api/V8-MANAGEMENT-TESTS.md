# V8 | Appointment conversation checks

These are synthetic development scenarios for Modules 1 and 3. No messages came from customers. The same scenarios guided fixes, so the counts measure regression behavior only.

## What changed

- Customers can describe a move before giving the booking reference. The server retains structured date and time fields while requesting the code. An afternoon menu can resolve "kul 2" as 14:00.
- "Same time" or "masa yang sama" uses the confirmed start time on the requested new date. "Ada slot lain tak?" searches after the last displayed start time on that day. The next menu may extend beyond the original preferred window.
- A correction such as "eh tukar ke yg kedua lah" replaces the pending choice. Invalid numbers or incomplete codes invalidate previous confirmation authority. Re-select before confirming.
- "Jangan cancel dulu" abandons cancellation. Fee questions defer to the merchant. Cancellation requires a fresh request and CONFIRM CANCEL.

## Evidence

The first 15 scenarios in tests/test_management_context.py yielded 3 passes and 12 failures on V7, then 15 passes after changes. Six additional cases cover later slots, keeping a visit, same-time wording, omitted dates and incomplete codes. All 21 passed. The complete API suite passed 182 tests with one dependency deprecation warning.

From apps/api run python -m pytest -q. With the local preview on port 18088 run python -m tests.probe_management result.json. The probe uses a new test booking, cancels it on completion and retains cancelled history. Use a test calendar with free Monday and Tuesday slots.

The recorded 17-turn HTTP run exercised an English/Malay request, a second menu, invalid choice, blocked confirmation, valid customer move, merchant move, withdrawal of cancellation, explicit cancellation and a fresh availability check. The local model suggested availability on two turns. The backend handled transaction decisions. No model weights changed. No real WhatsApp delivery, GPT API calls or deployed calendar sync were tested.
