# Ethan's integration test guide

Use **Manglish appointment** for the first pass. It contains the executable Appointment node. The older general chat template does not run this calendar. Use fictional customer messages and test accounts only.

## 1. Install from the repository root

These PowerShell commands target Windows, Python 3.12 and Node 24 with npm. Use a fresh checkout or separate directory. Keep existing environment files and local calendars. Do not commit keys, SQLite files or chat transcripts.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r apps/api/requirements.txt -r apps/api/requirements-dev.txt
.\.venv\Scripts\python.exe -m pip check
Set-Location apps/web
npm ci
npm ci --prefix preview
node preview/build.cjs
Set-Location ../api
..\..\.venv\Scripts\python.exe -m pytest -q
..\..\.venv\Scripts\python.exe -m tests.smoke_preview
~~~

Expected smoke result: Malaysia time zone works, preview assets load, a test booking survives server restart, and the merchant can reschedule and cancel it. This test creates its own temporary database and needs no provider keys. Rebuild the preview after changing web UI code or running npm ci again.

## 2. Run the isolated demo first

From apps/api, in a fresh PowerShell window, set the following process-only values. The date is intentionally fixed for reproducibility.

~~~powershell
$env:DEMO_ANCHOR_DATE = '2026-11-12'
$env:TEST_CALENDAR_DB = Join-Path $env:TEMP ("appointment-" + [guid]::NewGuid() + ".sqlite3")
$env:APPOINTMENT_NLU_PROVIDER = 'rules'
$env:APPOINTMENT_REPLY_PROVIDER = 'rules'
Remove-Item Env:APPOINTMENT_LLM_PORT -ErrorAction SilentlyContinue
..\..\.venv\Scripts\python.exe preview.py
~~~

Open http://127.0.0.1:18090/. Use the default aircon example. This loopback-only preview uses a local demo identity. Never expose it as the authenticated API. Close this terminal before using live dates.

| Send in order | Expected result |
|---|---|
| nak book aircon service kat PJ esok pagi, harga berapa and berapa lama? | 90 minutes, no invented price, Friday 13 November 2026 morning options |
| yg kedua tu boleh tak? | Check option 2 without holding it |
| 2 | 09:30 held for 15 minutes |
| lusa same time | 09:30 on Saturday 14 November is outside Saturday hours. The original hold stays in place. |
| KEEP | Original 09:30 on Friday remains held |
| RELEASE | No booking made |

Start again. Ask for `book chemical wash PJ 12/11`. Expect a month-name clarification. A number in that prompt resolves the date, not a reservation. To test persistence use the smoke test above. Resetting a chat does not free an existing hold, so send RELEASE first.

## 3. Run the full team application

Use your own authorized project configuration in ignored files. Keep variable values private. Never put a service key or provider key in the web file. Do not overwrite a working .env.

**apps/api/.env**

~~~dotenv
SUPABASE_URL=<team URL>
SUPABASE_ANON_KEY=<team public key>
SUPABASE_SERVICE_KEY=<server-only key configured by project owner>
APPOINTMENT_NLU_PROVIDER=rules
APPOINTMENT_REPLY_PROVIDER=rules
RUNTIME_LLM_MODEL=gpt-4o-mini
RUNTIME_VISION_MODEL=gpt-4o
~~~

**apps/web/.env.local**

~~~dotenv
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
NEXT_PUBLIC_SUPABASE_URL=<same team URL>
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=<team public key>
~~~

The web client also accepts NEXT_PUBLIC_SUPABASE_ANON_KEY for older configurations. The publishable key takes precedence. Restart the API after configuration changes and rebuild the web app after changing public variables. The first Next build needs Google Fonts access.

In a fresh terminal at the repository root:

~~~powershell
Set-Location apps/api
..\..\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
~~~

In another terminal at the repository root:

~~~powershell
Set-Location apps/web
npm run build
npm run start -- -H 127.0.0.1 -p 3000
~~~

1. Open http://127.0.0.1:3000/login and sign in with your own test merchant account. Open Builder → Manglish appointment → Test chat. The API root and /test-db alone do not prove an authenticated database connection.
2. Pick a future working day in YYYY-MM-DD form. Check a slot, hold it, then CONFIRM. Open Manage appointments and verify the area, time and booking reference. Move it to another working day. Refresh and cancel only the test record you created.
3. Try two sessions for the same merchant before either selects a slot. Only one should get the same time. Release outstanding holds. A different test merchant must not see these records.
4. Optional provider test: the API owner sets OPENAI_API_KEY privately and APPOINTMENT_NLU_PROVIDER=openai, then restarts. After viewing options, send `wallet kena standby berapa ah` once. Inspect the trace for GPT-4o-mini and check that the options survive. A fallback proves continuity, not provider connectivity. Separate AI Reply and quote nodes may incur extra charges. Restore rules mode after testing.
5. Optional Module 2 test: Ethan selects an existing authorized test rubric in Photo quote + appointment. Check a supported test image and a low-confidence image. The former can continue to appointment on the next input. The latter should escalate according to the quote settings. No real customer photos.

If login succeeds but the API returns 401, verify both apps point to the same Supabase project and the API owner configured SUPABASE_SERVICE_KEY. The current merchant authentication module uses it for token validation. Do not send it in chat. If the standalone app returns 500 for app.js, build the separate preview bundle in step 1.

Record the revision, test date, status, expected and actual behaviour. Redact provider keys, access tokens and booking references before sharing screenshots. Refer to the [module contract](appointment-interface.md) and [Supabase proposal](appointment-storage-proposal.md).
