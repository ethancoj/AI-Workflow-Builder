"""Synthetic conversation checks; never use the real calendar."""
import json
import os
import sys
import tempfile
from pathlib import Path
import pytest
from runtime.appointments import turn

FLOW = json.loads((Path(__file__).parent / "fixtures/appointment.json").read_text())
NODE = next(n for n in FLOW["nodes"] if n["type"] == "appointment")
BOOK = "book aircon service PJ esok pagi"
EXAMPLES = {
    "recall": ([BOOK,"wait what did i pick again ah?"], ["Aircon Service","PJ","2026-11-13","!is held"]),
    "too_early": ([BOOK,"all these a bit too early for me lah"], ["10:30-", "!is held"]),
    "repeat": ([BOOK,"can show me those timings one more time"], ["09:00-", "10:00-"]),
    "symptoms": (["my aircon blowing hot air only sia","pj"], ["PJ","!What symptoms","!Apa simptom"]),
    "interruption": ([BOOK,"need to ask my mum first can","2"], ["09:30 is held"]),
    "cheaper": ([BOOK,"got discount if i pay cash ah","3"], ["10:00 is held"]),
    "duration": ([BOOK,"how much of my day should i set aside for this"], ["90"]),
    "latest": ([BOOK,"what's the latest u can come that day?"], ["15:30-17:00", "!is held"]),
    "early": (["book aircon service PJ esok petang","can come before lunch instead ah"], ["09:00-"]),
    "status": ([BOOK,"so am i booked already?"], ["!appointment confirmed","!is held","BOOK"]),
    "service": (["what can u guys help with", "the chemical one", "how long would that take?"], ["120"]),
    "delayed": ([BOOK,"let me get back to you", "first one pls"], ["09:00 is held"]),
}


def run_case(name):
    messages, checks = EXAMPLES[name]
    ticket = None
    turns = []
    for message in messages:
        reply, ticket, note = turn(name, FLOW, NODE, ticket, message)
        turns.append(dict(message=message, reply=reply, trace=note))
    return {"passed": all(s[1:] not in reply if s.startswith("!") else s in reply for s in checks),
            "turns": turns, "checks": checks}


@pytest.mark.parametrize("name", EXAMPLES)
def test_free(name, monkeypatch, tmp_path):
    monkeypatch.setenv("TEST_CALENDAR_DB", str(tmp_path/"db"))
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-12")
    monkeypatch.delenv("APPOINTMENT_LLM_PORT", raising=False)
    case = run_case(name)
    assert case["passed"], case


@pytest.mark.parametrize("message,action,expected", [
    ("could we push it back a bit", "later", "10:30-"),
    ("I lost track of the choices", "repeat_options", "09:00-"),
    ("let me sleep on it", "pause", "ready"),
    ("what about right before closing", "latest", "15:30-"),
    ("do I already have a reservation", "booking_status", "Not yet. These are just suggestions."),
])
def test_semantic_action(monkeypatch, tmp_path, message, action, expected):
    from runtime import dialogue
    monkeypatch.setenv("TEST_CALENDAR_DB", str(tmp_path/"db"))
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-12")
    monkeypatch.delenv("APPOINTMENT_LLM_PORT", raising=False)
    _, ticket, _ = turn("demo", FLOW, NODE, None, BOOK)
    monkeypatch.setattr(dialogue, "plan", lambda *_: (dict(action=action, language="en"), "stub"))
    reply, _, note = turn("demo", FLOW, NODE, ticket, message)
    assert expected in reply and "is held" not in reply, (reply, note)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(TEST_CALENDAR_DB=str(Path(tmp)/"db"), DEMO_ANCHOR_DATE="2026-11-12",
                          APPOINTMENT_LLM_PORT="18085" if "--live" in sys.argv else "")
        results = {}
        for name in EXAMPLES:
            results[name] = run_case(name)
            Path(sys.argv[1]).write_text(json.dumps(results, indent=2), encoding="utf8")
            if not results[name]["passed"]:
                print(name, results[name]["turns"][-1]["reply"][:85])
        print(sum(r["passed"] for r in results.values()), "/", len(results))
