"""Additional synthetic change-of-mind and interruption scenarios."""
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from runtime.appointments import turn

GRAPH = json.loads((Path(__file__).parent / "fixtures/appointment.json").read_text())
NODE = next(n for n in GRAPH["nodes"] if n["type"] == "appointment")
START = "boleh book troubleshooting kat Subang esok ptg?"
REVISIONS = {
    "earlier": (["earlier sikit boleh?"], ["12:30-"]),
    "specific_later": (["after 3pm got ah?"], ["15:30-", "!15:00-"]),
    "not_tmr": (["tmr cannot la", "monday same time"], ["2026-11-16", "13:00-"]),
    "switch_window": (["petang x boleh la, pagi leh?"], ["09:00-", "!13:00-"]),
    "restart": (["forget it lah start over", "1"], ["!is held"]),
    "new_area": (["actually kat shah alam", "last one"], ["Shah Alam", "14:00 is held"]),
    "not_area": (["bukan Subang la", "petaling jaya", "1"], ["in PJ", "13:00 is held"]),
    "pause": (["jap ah tanya wife dulu", "ok no 2"], ["13:30 is held"]),
    "thanks": (["thanks ya", "can take the 3rd one pls"], ["14:00 is held"]),
    "price": (["how much ah?", "the middle one"], ["13:30 is held"]),
    "question": (["yang last tu still available?"], ["14:00", "!is held"]),
    "typo": (["yg 2 tu boleh tak?"], ["13:30", "!is held"]),
    "no_confirm": (["2", "ok can lah"], ["CONFIRM", "!appointment confirmed"]),
    "question_hold": (["2", "boleh confirm ke?"], ["13:30", "!appointment confirmed"]),
    "cancel_hold": (["3", "x jadi boss"], ["released"]),
    "hold_change": (["1", "tukar ke no 3", "confirm"], ["confirmed", "14:00"]),
    "decline": (["not the first one please"], ["!is held"]),
    "two_units": (["2 units ya"], ["!is held"]),
    "time": (["2pm can?"], ["14:00-", "!is held"]),
    "late_release": (["2", "release pls"], ["released"]),
}


def simulate(name):
    messages, checks = REVISIONS[name]
    ticket = None
    turns = []
    for message in [START, *messages]:
        answer, ticket, note = turn(name, GRAPH, NODE, ticket, message)
        turns.append(dict(message=message, reply=answer, trace=note))
    passed = all(x[1:] not in answer if x.startswith("!") else x in answer for x in checks)
    return dict(passed=passed, checks=checks, turns=turns)


@pytest.mark.parametrize("name", REVISIONS)
def test_revision(name, monkeypatch, tmp_path):
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-12")
    monkeypatch.setenv("TEST_CALENDAR_DB", str(tmp_path / "cases.db"))
    monkeypatch.delenv("APPOINTMENT_LLM_PORT", raising=False)
    result = simulate(name)
    assert result["passed"], result["turns"][-1]


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        os.environ.update(DEMO_ANCHOR_DATE="2026-11-12", TEST_CALENDAR_DB=str(Path(tmp)/"cases.db"), APPOINTMENT_LLM_PORT="")
        results = {k:simulate(k) for k in REVISIONS}
        for k,v in results.items():
            if not v["passed"]:
                print(k, v["turns"][-1]["reply"][:90])
        Path(sys.argv[1]).write_text(json.dumps(results, indent=2), encoding="utf8")
        print(sum(r["passed"] for r in results.values()), "/", len(results))
