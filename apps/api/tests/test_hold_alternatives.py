"""Synthetic local chat scenarios. No shared calendar or provider calls."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from tests.test_appointments import flow, send, reply, REQUEST


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "rules")
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "rules")


def held(flow):
    return send(flow, "1", send(flow, REQUEST))


@pytest.mark.parametrize("message,detail", [
    ("eh tukar ke lusa petang boleh?", "2026-11-14"),
    ("PJ tak jadi, kat Klang la", "in Klang"),
    ("bukan chemical wash, aircon service je", "Aircon Service"),
    ("actually make it 3pm", "15:00"),
    ("esok tak boleh, lusa pagi", "2026-11-14"),
    ("change to Subang lusa pagi", "in Subang"),
])
def test_switch(flow, tmp_path, message, detail):
    original = held(flow)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        expiry = db.execute("SELECT expires FROM chats WHERE slot IS NOT NULL").fetchall()
    updated = send(flow, message, original)
    assert "Alternatives" in reply(updated) and detail in reply(updated).split("Alternatives")[1]
    assert "Nothing is reserved" not in reply(updated)
    send(flow, "confirm", original, status=422)
    blocked = send(flow, "confirm", updated)
    assert "KEEP" in reply(blocked) and not blocked["finished"]
    swapped = send(flow, "1", blocked)
    assert "Changed." in reply(swapped) and detail in reply(swapped)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        assert db.execute("SELECT expires FROM chats WHERE slot IS NOT NULL").fetchall() == expiry
    assert detail in reply(send(flow, "confirm", swapped))


def test_repair_keep(flow):
    s = send(flow, "eh bukan PJ", held(flow))
    assert "Which area" in reply(s)
    s = send(flow, "1", s)
    assert "Which area" in reply(s)
    s = send(flow, "Klang", s)
    assert "in Klang" in reply(s)
    s = send(flow, "yang asal", s)
    assert "in PJ" in reply(send(flow, "confirm", s))


def test_release_while_viewing(flow):
    s = send(flow, "lusa petang", held(flow))
    assert "released" in reply(send(flow, "release", s))
    assert "09:00-" in reply(send(flow, REQUEST))


@pytest.mark.parametrize("text", ["lusa same time", "tukar ke lusa masa sama", "lusa waktu sama"])
def test_same_time_means_selected_start(flow, text):
    s = send(flow, "2", send(flow, REQUEST))
    assert "09:30 is held" in reply(s)
    s = send(flow, text, s)
    assert "2026-11-14" in reply(s) and "1. 09:30-" in reply(s)
    assert "2026-11-14 at 09:30" in reply(send(flow, "1", s))


def test_two_customers_race(flow, tmp_path):
    a = send(flow, "lusa petang", held(flow))
    b = send(flow, "book chemical wash lusa petang kat PJ")
    assert "13:00-" in reply(a) and "13:00-" in reply(b)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda s: reply(send(flow, "1", s)), [a, b]))
    assert sum("13:00 is held" in r for r in results) == 1
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        rows = db.execute("SELECT slot FROM chats WHERE slot IS NOT NULL").fetchall()
    assert len(rows) == (1 if "Changed." in results[0] else 2)


def test_lost_alternative_keeps_original(flow):
    a = send(flow, "lusa petang", held(flow))
    b = send(flow, "book chemical wash lusa petang kat PJ")
    assert "13:00 is held" in reply(send(flow, "1", b))
    missed = send(flow, "1", a)
    assert "09:00 is held" in reply(missed) and "Changed." not in reply(missed)
    kept = send(flow, "KEEP", missed)
    assert "2026-11-13 at 09:00" in reply(send(flow, "confirm", kept))
