"""Date clarification is separate from authorizing a booking."""
import pytest

from runtime import rojak
from tests.test_appointments import flow, send, reply
from tests.test_handoff import welcome
from tests.test_management import book, manage


@pytest.mark.parametrize("answer,iso", [
    ("Nov", "2026-11-12"), ("12 November", "2026-11-12"), ("November 12", "2026-11-12"),
    ("Disember", "2026-12-11"), ("Dec", "2026-12-11"), ("bulan Dis", "2026-12-11"),
    ("11 Dec 2026", "2026-12-11"), ("1", "2026-11-12"), ("2", "2026-12-11"),
    ("2026-11-17", "2026-11-17"),
])
def test_ask_before_offering(flow, answer, iso):
    first = send(flow, "nak book chemical wash PJ 12/11 kul 3.30 ptg")
    assert "12 November 2026 atau 11 Disember 2026" in reply(first)
    assert "15:30-" not in reply(first)
    second = send(flow, answer, first)
    assert "Chemical Wash in PJ on " + iso in reply(second)
    assert "15:30-17:00" in reply(second) and "is held" not in reply(second)
    assert "15:30 is held" in reply(send(flow, "1", second))


@pytest.mark.parametrize("text", ["yes", "ok", "confirm", "book 1", "not Nov", "Nov or Dec?", "November 11"])
def test_do_not_guess_or_hold(flow, text):
    offer = send(flow, "book chemical wash PJ esok")
    prompt = send(flow, "12/11/2026", offer)
    assert "12 November 2026 or 11 December 2026" in reply(prompt)
    retry = send(flow, text, prompt)
    assert reply(prompt) == reply(retry)
    assert "2026-12-11" in reply(send(flow, "Dec", retry))


def test_date_after_time(flow):
    first = send(flow, "book chemical wash PJ 3pm")
    second = send(flow, "2/1", first)
    assert "2 January 2027 or 1 February 2027" in reply(second)
    assert "15:00-16:30" in reply(send(flow, "Feb", second))


def test_date_only_start(flow):
    first = send(flow, "12/11")
    assert "12 November 2026 or 11 December 2026" in reply(first)
    second = send(flow, "Nov", first)
    assert "service" in reply(second).lower()
    assert "2026-11-12" in reply(send(flow, "chemical wash PJ", second))


def test_conflicting_time_still_needs_clarification(flow):
    first = send(flow, "book chemical wash PJ 12/11 3pm pagi")
    second = send(flow, "Dec", first)
    assert "slot_suggested" not in second["trace"][-1]["note"]
    assert "15:00-16:30" in reply(send(flow, "3pm", second))


@pytest.mark.parametrize("text,iso", [
    ("13/11", "2026-11-13"), ("11/13", "2026-11-13"), ("12/12", "2026-12-12"),
    ("2026-11-12", "2026-11-12"),
])
def test_single_reading(flow, text, iso):
    assert rojak.parse_temporal(text)["anchorDate"] == iso
    assert iso in reply(send(flow, "book chemical wash PJ " + text))


def test_reschedule_keeps_original_until_confirmed(flow):
    ref = book(flow)
    first = send(flow, "tukar " + ref + " 12/11 2pm")
    assert "11 Disember" in reply(first)
    second = send(flow, "Disember", first)
    assert "2026-12-11" in reply(second) and "14:00" in reply(second)
    proposed = send(flow, "1", second)
    assert manage()["bookings"][0]["date"] == "2026-11-13"
    send(flow, "confirm", proposed)
    assert manage()["bookings"][0]["date"] == "2026-12-11"


def test_handoff_date_question(welcome):
    first = send(welcome, "book chemical wash PJ 12/11 3pm")
    prompt = send(welcome, "yes", first)
    assert "12 November 2026 or 11 December 2026" in reply(prompt)
    offer = send(welcome, "Dec", prompt)
    assert "Chemical Wash in PJ on 2026-12-11" in reply(offer) and "15:00-" in reply(offer)
