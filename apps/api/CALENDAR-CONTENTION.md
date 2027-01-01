# Appointment contention in Test Chat

## What happens when a slot disappears?

Two customers can see the same availability. Only a successful selection creates a temporary hold. If another customer has already taken the time, the server rechecks the calendar under the same SQLite write transaction and removes stale options. A refreshed menu always requires a new customer choice.

For example, a 09:00 visit lasting 90 minutes with a 30-minute travel buffer blocks starts before 11:00. A customer who requested exactly 09:00 is asked for a different time. A customer who asked for the day's availability can receive a new list starting at 11:00. A full day or blackout cannot be bypassed by refreshing.

## Local evaluation

Run these commands from apps/api in the API environment after building the [standalone preview](APPOINTMENTS.md).

~~~sh
python -m tests.probe_contention
python -m pytest -q tests/test_contention.py
python -m tests.smoke_preview
~~~

The HTTP probe starts a loopback server with a fresh temporary SQLite file for each of five rounds. In each round, 16 synthetic conversations first receive the same offer for 16 November 2026. A thread barrier releases 16 competing selections. Two further waves replay the winning confirmation and race merchant cancellations against reschedules using the same booking version. Each wave contains 16 requests. No external model or customer messaging is involved.

| Result across five rounds | Before (ff29284) | After |
| --- | ---: | ---: |
| Successful holds out of 80 selections | 5 | 5 |
| Conflicting selections | 75 | 75 |
| Losing sessions retaining starts before 11:00 | 75 | 0 |
| Confirmed bookings after 80 confirmation requests | 5 | 5 |
| Duplicate confirmations rejected (HTTP 422) | 75 | 75 |
| Successful edits from 80 competing requests | 5 | 5 |
| Outdated edits rejected (HTTP 409) | 75 | 75 |

The stale-menu count measures the options stored in the losing sessions after selection. The fix improves recovery after a conflict. The baseline already prevented duplicate bookings in these runs. The separate boundary test advances a simulated clock to 899 and 900 seconds of a 15-minute hold and checks that the old ticket cannot confirm over the new holder.

These results cover a single local server and SQLite. They do not establish production throughput, cross-server locking or WhatsApp delivery behaviour. Repeat the same scenarios against the shared calendar before deployment.
