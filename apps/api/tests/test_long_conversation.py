"""Offline synthetic multi-turn behaviour checks through the builder test endpoint."""
import json
import sqlite3

import pytest

from tests.evaluate_industries import EXAMPLES
from tests.test_appointments import flow, send, reply, REQUEST


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "rules")
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "rules")
    monkeypatch.setenv("OPENAI_API_KEY", "")


@pytest.mark.parametrize("shop", EXAMPLES)
def test_long_search(flow, shop):
    flow["nodes"][1]["data"].update(shop)
    a, b = shop["services"].split(", ")[:2]
    first, second = shop["minutes"].split(", ")[:2]
    state = None
    for text, expected in [
        (f"nak book {a} kat PJ esok pagi, berapa lama and harga macam mana?", [a, first+" minit", "Harga", "09:00-"]),
        ("yang kedua tu habis pukul berapa, mahal tak?", ["Pilihan 2", "Harga"]),
        ("korang cover mana and buka sampai pukul berapa?", ["Subang Jaya", "09:00-18:00"]),
        ("tukar ke subang", ["in Subang Jaya"]),
        (f"eh bukan {a}, {b} je", [b, "in Subang Jaya"]),
        ("lusa petang", ["2026-11-14", "13:00-"]),
        ("how long and how much ah", [second+" minutes", "price"]),
        ("which area again", [b, "Subang Jaya"]),
        ("what was my original plan?", [a, "Petaling Jaya", "2026-11-13"]),
        ("which area again", [b, "Subang Jaya"]),
        ("go back to my original plan", [a, "Petaling Jaya", "09:30-"]),
        ("2", [a, "Petaling Jaya", "09:30 is held"]),
        ("release", ["released"]),
    ]:
        state = send(flow, text, state)
        assert all(word in reply(state) for word in expected), (text, reply(state))


def test_undo_twice_and_reset(flow):
    s = send(flow, REQUEST)
    s = send(flow, "eh kat Klang instead", s)
    s = send(flow, "lusa petang", s)
    s = send(flow, "undo last change", s)
    assert "Klang on 2026-11-13" in reply(s)
    s = send(flow, "undo", s)
    assert "PJ on 2026-11-13" in reply(s)
    s = send(flow, "reset", s)
    assert "earlier search" in reply(send(flow, "what was my original plan?", s))


def test_restore_rechecks_calendar(flow):
    s = send(flow, "lusa petang", send(flow, REQUEST))
    assert "09:00 is held" in reply(send(flow, "1", send(flow, REQUEST)))
    s = send(flow, "balik yang asal", s)
    assert "09:00-" not in reply(s)
    assert "09:00 is held" not in reply(send(flow, "1", s))


def test_history_is_bounded_and_isolated(flow, tmp_path):
    s = send(flow, REQUEST)
    for area in ["Klang", "PJ", "Subang", "Klang", "Shah Alam", "Subang", "Klang"]:
        s = send(flow, area, s)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        raw = db.execute("SELECT state FROM chats WHERE ticket=?", (s["state"]["appointmentTicket"],)).fetchone()[0]
    entries = json.loads(raw)["searches"]
    assert len(entries) == 5 and entries[0]["location"] == "PJ"
    assert all("choices" not in item and "recent" not in item for item in entries)
    assert "earlier search" in reply(send(flow, "what was my original plan?"))


@pytest.mark.parametrize("text", ["book option 1, how long and how much?", "2, price and duration?",
                                  "option 2 ends what time and how much?"])
def test_questions_never_reserve(flow, text):
    s = send(flow, text, send(flow, REQUEST))
    assert "price" in reply(s) and "is held" not in reply(s)
    assert "09:00 is held" in reply(send(flow, "1", s))


def test_held_and_alternative_have_distinct_context(flow):
    s = send(flow, "1", send(flow, REQUEST))
    s = send(flow, "berapa lama dan berapa harga?", s)
    assert "90 minit" in reply(s) and "Harga" in reply(s)
    s = send(flow, "bukan chemical wash, gas top-up je", s)
    s = send(flow, "how much and how long?", s)
    assert "45 minutes" in reply(s) and "still held" in reply(s)
    assert "Chemical Wash" in reply(send(flow, "KEEP", s))


def test_catalogue_question_then_fragments(flow):
    s = send(flow, "Chemical Wash brp harga and berapa lama?")
    assert "90 minit" in reply(s) and "Harga" in reply(s)
    s = send(flow, "Klang", s)
    assert "Chemical Wash in Klang" in reply(send(flow, "esok petang", s))


@pytest.mark.parametrize("message", [
    "nak book chemical wash PJ esok pagi brp lama harga brp",
    "book chemical wash at PJ tomorrow morning how long and how much",
    "how much and how long ah? nak book Chemical Wash kat PJ esok pagi",
])
def test_compact_booking_with_questions(flow, message):
    result = reply(send(flow, message))
    assert "09:00-10:30" in result and "90" in result
    assert "price" in result or "Harga" in result


def test_local_multi_question_avoids_api(flow, monkeypatch):
    from runtime import cloud_nlu
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(cloud_nlu, "request", lambda _: pytest.fail("unexpected request"))
    s = send(flow, "book Aircon Service PJ esok pagi, how long and how much?")
    assert "60 minutes" in reply(s)
    s = send(flow, "area mana and services apa?", s)
    assert "Klang" in reply(s) and "Gas Top-Up" in reply(s)
    assert "PJ" in reply(send(flow, "what was my original plan?", s))
