"""AI-authored development conversations, not independent customer data.
Run as a script with --live for the local model. No production calendar is used.
"""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from runtime.appointments import turn

GRAPH = json.loads((Path(__file__).parent / "fixtures/appointment.json").read_text())
NODE = next(n for n in GRAPH["nodes"] if n["type"] == "appointment")
BASE = "nak book aircon service kat PJ esok pagi"
FAULT = "aircond kat rumah asyik trip bila on lah"
CASES = {
    "ordinal": ([BASE, "yang kedua tu lah"], ["09:30 is held"]),
    "repair": ([FAULT, "pj je", "esk ptg boleh tak"], ["Troubleshooting in PJ", "13:00-"]),
    "area_fix": ([BASE, "eh bukan PJ la, kat Klang actually"], ["in Klang", "09:00-"]),
    "window_fix": ([BASE, "pagi tak boleh la, petang pulak?"], ["13:00-"]),
    "price_pause": ([BASE, "berapa eh?", "no 2 pls"], ["09:30 is held"]),
    "later": ([BASE, "ada lagi lewat sikit tak?"], ["10:30-"]),
    "repeat": ([BASE, "sorry boleh repeat slot tadi?"], ["1. 09:00-", "2. 09:30-"]),
    "hold_memory": ([BASE, "2", "eh tadi pukul berapa ya?"], ["09:30", "CONFIRM"]),
    "hold_swap": ([BASE, "2", "actually nak yang first la"], ["09:00 is held"]),
    "hold_cancel": ([BASE, "1", "tak jadi lah"], ["released"]),
    "pause": ([BASE, "wait ah i check first", "ok ambil yg last"], ["10:00 is held"]),
    "negated": ([BASE, "jangan book dulu tau", "2"], ["!is held"]),
    "fragment": (["nak book chemical wash", "subang je", "tmrw aft can ah"], ["Chemical Wash in Subang", "13:00-"]),
    "clarify": ([BASE, "yang 2 tu pukul berapa?"], ["09:30", "!is held"]),
    "service_swap": ([BASE, "eh tukar chemical wash la"], ["Chemical Wash in PJ", "09:00-11:00"]),
    "duration": ([BASE, "berapa lama eh?", "first one pls"], ["09:00 is held"]),
    "date_fix": ([BASE, "esok tak boleh, lusa pagi can?"], ["2026-11-14", "10:00-"]),
    "no_area": ([BASE, "sorry bukan PJ", "Klang"], ["in Klang", "09:00-"]),
    "wrong_area": ([BASE, "eh bukan PJ, kat Melaka", "1"], ["!is held"]),
    "number_suffix": ([BASE, "2 la boss"], ["09:30 is held"]),
    "number_prefix": ([BASE, "slot no. 3 please"], ["10:00 is held"]),
    "first": ([BASE, "1st one can"], ["09:00 is held"]),
    "malay": ([BASE, "saya nak yg ke 2 tu"], ["09:30 is held"]),
    "explicit_time": ([BASE, "9.30am boleh?"], ["09:30-", "!is held"]),
    "after_lunch": ([BASE, "lepas lunch ok?"], ["13:00-"]),
    "hold_uncertain": ([BASE, "1", "confirm ke?"], ["CONFIRM", "!appointment confirmed"]),
    "hold_yes": ([BASE, "1", "ok confirm lah"], ["appointment confirmed"]),
    "no_choice": (["hi boss","yang kedua"], ["!is held"]),
    "decline_choice": ([BASE, "tak nak yang kedua"], ["!is held"]),
    "bad_number": ([BASE,"no 9", "1"], ["09:00 is held"]),
    "repeat_price": ([BASE, "harga brp", "slot tadi apa ah"], ["09:00-", "10:00-"]),
    "negative_time": ([BASE, "pagi cannot lah"], ["!09:00-", "!is held"]),
}


def simulate(name):
    messages, checks = CASES[name]
    ticket = None
    turns = []
    for message in messages:
        answer, ticket, note = turn(name, GRAPH, NODE, ticket, message)
        turns.append(dict(message=message, reply=answer, trace=note))
    passed = all(x[1:] not in answer if x.startswith("!") else x in answer for x in checks)
    return dict(passed=passed, checks=checks, turns=turns)


@pytest.mark.parametrize("name", CASES)
def test_context(name, monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-12")
    monkeypatch.setenv("TEST_CALENDAR_DB", str(tmp_path / "cases.db"))
    monkeypatch.delenv("APPOINTMENT_LLM_PORT", raising=False)
    result = simulate(name)
    assert result["passed"], result["turns"][-1]


if __name__ == "__main__":
    live = "--live" in sys.argv
    with TemporaryDirectory() as tmp:
        os.environ.update(DEMO_ANCHOR_DATE="2026-11-12", TEST_CALENDAR_DB=str(Path(tmp)/"cases.db"))
        os.environ["APPOINTMENT_LLM_PORT"] = "18085" if live else ""
        results = {}
        for key in list(CASES)[:12] if live else CASES:
            result = results[key] = simulate(key)
            if not result["passed"]:
                print(key, result["turns"][-1]["reply"][:100])
            if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
                Path(sys.argv[1]).write_text(json.dumps(results, indent=2), encoding="utf8")
        print(sum(r["passed"] for r in results.values()), "/", len(results))
