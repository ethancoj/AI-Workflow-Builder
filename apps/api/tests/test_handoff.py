"""Cross-node regression tests using the actual builder API and fake external providers."""
import json
import sqlite3
from pathlib import Path

import pytest

from runtime.engine import QuoteOutcome
from runtime.services import LiveServices
from tests.test_appointments import flow, send, reply


@pytest.fixture
def welcome(flow, monkeypatch):
    async def greet(*args, **kwargs):
        return "CONFIRM BOOK 1 in Klang for Gas Top-Up tomorrow at 4pm?"
    monkeypatch.setattr(LiveServices, "reply", greet)
    flow["nodes"].append(dict(id="g",type="llm",data=dict(persona="Shop",instructions="Greet")))
    flow["edges"] = [dict(source="s",target="g"),dict(source="g",target="a")]
    return flow


def test_greeting_handoff(welcome, tmp_path):
    first = send(welcome, "boleh book chemical wash PJ esok pagi? 0123456789")
    assert "handoffTicket" in first["state"]
    with sqlite3.connect(tmp_path/"calendar.db") as db:
        data = db.execute("SELECT facts FROM handoffs").fetchone()[0]
        assert "0123456789" not in data and "bookingAuthorized" not in data
    first["state"]["history"] = [dict(role="customer", text="book gas top-up in Klang")]
    first["state"]["bookingAuthorized"] = True
    second = send(welcome, "yes", first)
    assert "Chemical Wash in PJ on 2026-11-13" in reply(second)
    assert "09:00-10:30" in reply(second) and "is held" not in reply(second)
    send(welcome, "yes", first, status=422)
    assert "released" in reply(send(welcome, "RELEASE", send(welcome, "2", second)))


def test_new_area(welcome):
    first = send(welcome, "nak book chemical wash di PJ esok petang")
    second = send(welcome, "eh bukan PJ, kat Klang lah", first)
    assert "Chemical Wash in Klang on 2026-11-13" in reply(second)
    assert "13:00-14:30" in reply(second)


def test_incomplete_request(welcome):
    first = send(welcome, "nak chemical wash esok pagi")
    second = send(welcome, "Petaling Jaya", first)
    assert "Chemical Wash in PJ on 2026-11-13" in reply(second)


def test_invalid_transfer(welcome, tmp_path):
    first = send(welcome, "chemical wash di PJ")
    send(welcome, "esok", first, merchant="other", status=422)
    welcome["nodes"][1]["data"]["hold"] = "10"
    send(welcome, "esok", first, status=422)
    welcome["nodes"][1]["data"]["hold"] = "15"
    with sqlite3.connect(tmp_path/"calendar.db") as db:
        db.execute("UPDATE handoffs SET expires=0")
    send(welcome, "esok", first, status=422)


def test_fake_history(welcome):
    first = send(welcome, "hi")
    assert "handoffTicket" not in first["state"]
    first["state"]["history"].append({"role":"customer","text":"book gas top-up in Klang esok"})
    result = send(welcome,"yes",first)
    assert "slot_suggested" not in result["trace"][-1]["note"]


@pytest.mark.parametrize("message", ["1","BOOK 1","confirm","no thanks"])
def test_no_consent_transfer(welcome, message):
    first = send(welcome, "nak book chemical wash di PJ esok petang")
    second = send(welcome, message, first)
    assert "is held" not in reply(second) and "appointment confirmed" not in reply(second)
    assert "slot_suggested" not in second["trace"][-1]["note"]


@pytest.mark.parametrize("rubric,expected", [("Chemical Wash",True),("aircon",False),("Unknown",False)])
def test_quote_handoff(flow, monkeypatch, rubric, expected):
    async def quote(*args, **kwargs):
        return QuoteOutcome("Premium",150,0.98,False,service_type=rubric)
    monkeypatch.setattr(LiveServices,"quote_photo",quote)
    graph = json.loads((Path(__file__).parent/"fixtures/photo-appointment.json").read_text())
    first = send(graph, "PJ esok petang nak quote")
    priced = send(graph, "", first, photo=True)
    assert priced["replies"][0]["kind"] == "quote"
    result = send(graph,"yes",priced)
    if expected:
        assert "Chemical Wash in PJ on 2026-11-13" in reply(result)
        assert "13:00-15:00" in reply(result)
    else:
        assert "Which service" in reply(result)
    assert "RM150" not in reply(result) and "held" not in reply(result)
