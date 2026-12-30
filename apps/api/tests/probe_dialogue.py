"""Qualitative local-model probe. Each scenario starts with the same rule-built offer."""
import json
import os
import sys
import tempfile
from pathlib import Path

from tests.test_free_dialogue import FLOW, NODE, BOOK, turn

PROBES = [
    ("could we push it back a bit", "later"),
    ("I lost track of the choices", "repeat_options"),
    ("let me sleep on it", "pause"),
    ("what about right before closing", "latest"),
    ("do I already have a reservation", "booking_status"),
    ("boss saya kena hantar anak dulu, boleh lambat skit?", "later"),
    ("nak bincang dgn husband kejap", "pause"),
    ("tadi bagi pilihan apa eh lupa dah", "repeat_options"),
]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        os.environ.update(TEST_CALENDAR_DB=str(Path(directory)/"db"), DEMO_ANCHOR_DATE="2026-11-12")
        results = []
        for message, expected in PROBES:
            os.environ.pop("APPOINTMENT_LLM_PORT", None)
            _, ticket, _ = turn("probe", FLOW, NODE, None, BOOK)
            os.environ["APPOINTMENT_LLM_PORT"] = "18085"
            answer, _, note = turn("probe", FLOW, NODE, ticket, message)
            results.append(dict(message=message, expected=expected, trace=note, reply=answer))
            print(expected, note, answer[:48])
            Path(sys.argv[1]).write_text(json.dumps(results, indent=2), encoding="utf8")
