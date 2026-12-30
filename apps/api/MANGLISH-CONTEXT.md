# Manglish multi-turn regression notes

These are AI-authored development scenarios. They were used to diagnose and correct failures. They do not measure real-customer accuracy, independent generalisation or fluency. The model weights were unchanged.

| Run | Before | After | Messages per run |
|---|---:|---:|---:|
| Initial batch, rules only | 10/32 | 32/32 | 79 |
| Additional batch, rules only, added after initial fixes | 12/20 | 20/20 | 54 |
| First 12 initial scenarios with Qwen3.5-4B enabled | 3/12 | 12/12 | 31 |

The two baseline columns were collected at different development stages. The Qwen run overlaps the initial batch. The final live replay used 22 local AI responses and 9 deterministic turns, with no model outage reported. A scenario passes when its last response meets the specified required and excluded fragments. The traces include all turns. Negative checks only exclude specific outcomes. A separate 110-test suite includes the 52 scenarios, endpoint tests, concurrency, failed swaps, ticket rotation and expiry tests.

The calendar is isolated per run. The reference date is 12 November 2026 in Malaysia. Examples include a delayed decision, interruptions, changes in service or area, relative times, questions about numbered options and withdrawing consent. An explicit switch rechecks availability before replacing a temporary hold. It retains the original expiry. Confirmed bookings still need merchant help for changes.

## Reproduction

From apps/api use the project Python environment with pytest, httpx and tzdata. Run python -m pytest -q. To regenerate transcripts use the following commands with fresh output paths. For the last command start the local model on port 18085 first and inspect the trace for fallback.

    python -m tests.test_manglish_context first.json
    python -m tests.test_manglish_revisions extra.json
    python -m tests.test_manglish_context model.json --live

The localhost smoke test sent six synthetic messages through POST /api/runtime/test for Subang on 11 October 2027. The conversation paused, held option 2 at 09:30, recalled the time, switched to option 3 at 10:00 and released it. No real booking was made.
