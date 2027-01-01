"""Calendar contention, stale offers and the exact soft-lock boundary."""
from types import SimpleNamespace

import pytest

from runtime import appointments
from tests.test_appointments import flow, reply, send
from tests.test_management import manage


REQUEST = "book Chemical Wash PJ tomorrow"


@pytest.mark.parametrize("message", ["1", "repeat", "1 still available?", "what time"])
def test_reoffer_respects_travel_time(flow, message):
    offer = send(flow, REQUEST)
    winner = send(flow, "1", send(flow, REQUEST))
    updated = send(flow, message, offer)
    assert "updated times" in reply(updated)
    assert "1. 11:00-12:30" in reply(updated)
    assert "09:00-" not in reply(updated) and "10:30-" not in reply(updated)
    assert "11:00-" in reply(send(flow, REQUEST))  # refreshed list is not a hold
    second = send(flow, "1", updated)
    assert "11:00 is held" in reply(second)
    send(flow, "confirm", second)
    send(flow, "confirm", winner)
    assert sorted(b["start"] for b in manage()["bookings"]) == ["09:00", "11:00"]


def test_exact_time_conflict_requires_fresh_request(flow):
    original = send(flow, REQUEST + " 9am")
    send(flow, "1", send(flow, REQUEST))
    conflict = send(flow, "1", original)
    assert "Nothing is reserved" in reply(conflict) and "11:00" not in reply(conflict)
    assert "is held" not in reply(send(flow, "1", conflict))


def test_merchant_daily_limit_applies_to_refresh(flow):
    flow["nodes"][1]["data"]["cap"] = "1"
    original = send(flow, REQUEST)
    send(flow, "1", send(flow, REQUEST))
    result = send(flow, "repeat", original)
    assert "Nothing is reserved" in reply(result) and "11:00" not in reply(result)


def test_expired_hold_cannot_confirm_over_new_holder(flow, monkeypatch):
    now = 1_800_000_000
    monkeypatch.setattr(appointments, "time", SimpleNamespace(time=lambda: now))
    first = send(flow, "1", send(flow, REQUEST))
    now += 15 * 60 - 1
    assert "09:00-" not in reply(send(flow, REQUEST))
    now += 1
    next_offer = send(flow, REQUEST)
    assert "09:00-" in reply(next_offer)
    second = send(flow, "1", next_offer)
    send(flow, "confirm", first, status=422)
    send(flow, "confirm", second)
    booking, = manage()["bookings"]
    assert booking["start"] == "09:00" and len(booking["events"]) == 1
