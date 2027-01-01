"""Synthetic multi-turn tests. No real customers, cloud model or shared calendar."""
import pytest
from tests.test_appointments import flow, send, reply
from tests.test_management import book, manage


@pytest.mark.parametrize("request_text", [
    "boss boleh tukar booking saya ke lusa ptg tak?",
    "can i move my appointment to Saturday afternoon pls?",
    "nak reschedule appt lusa petang lah",
    "boleh postpone tempahan saya lusa ptg?",
])
def test_when_before_code(flow, request_text):
    ref = book(flow)
    prompt = send(flow, request_text)
    assert "private BK-" in reply(prompt)
    offer = send(flow, ref, prompt)
    assert "2026-11-14" in reply(offer) and "1. 13:00" in reply(offer)
    assert "14:00" in reply(send(flow, "kul 2 boleh?", offer))


def test_correct_choice(flow):
    ref = book(flow)
    offer = send(flow, "tukar "+ref+" lusa ptg")
    first = send(flow, "1", offer)
    second = send(flow, "eh tukar ke yg kedua lah", first)
    assert "13:30" in reply(second)
    assert "Rescheduled" in reply(send(flow,"confirm",second))
    assert manage()["bookings"][0]["start"] == "13:30"


@pytest.mark.parametrize("text", ["jangan cancel dulu", "don't cancel it", "tak jadi lah", "ada cancellation fee tak?", "cancel kena charge ke?"])
def test_withdraw_or_check_fee(flow, text):
    ref = book(flow)
    prompt = send(flow, "cancel "+ref)
    result = send(flow, text, prompt)
    assert "CONFIRM CANCEL" not in reply(result)
    if not result["finished"]:
        send(flow, "confirm cancel", result)
    assert manage()["bookings"][0]["version"] == 1


@pytest.mark.parametrize("text", ["9", "lusa or monday?", "BK-123", "esok 25:00", "not that one"])
def test_reject_stale_selection(flow, text):
    ref = book(flow)
    proposal = send(flow, "1", send(flow, "reschedule "+ref+" lusa pagi"))
    response = send(flow, text, proposal)
    send(flow, "confirm", response)
    assert manage()["bookings"][0]["version"] == 1


def test_more_and_keep(flow):
    ref = book(flow)
    offer = send(flow, "tukar "+ref+" lusa petang")
    later = send(flow, "ada slot lain tak?", offer)
    assert "1. 14:30" in reply(later)
    chosen = send(flow, "yg kedua", later)
    assert "15:00" in reply(chosen)
    assert send(flow, "tak jadi tukar lah", chosen)["finished"]
    assert manage()["bookings"][0]["version"] == 1


@pytest.mark.parametrize("wording", ["same time","masa yang sama","jam sama"])
def test_same_hour_on_new_day(flow, wording):
    ref = book(flow)
    offer = send(flow, ref, send(flow,"nak tukar booking lusa "+wording))
    assert "2026-11-14" in reply(offer) and "09:00" in reply(offer) and "2." not in reply(offer)


def test_time_without_date_before_ref(flow):
    ref = book(flow)
    offer = send(flow, ref, send(flow, "nak tukar booking petang"))
    assert "2026-11-13" in reply(offer) and "13:00" in reply(offer)


def test_correction_after_invalid_code(flow):
    ref = book(flow)
    offer = send(flow, ref, send(flow, "BK-123", send(flow, "reschedule lusa 2pm")))
    assert "2026-11-14" in reply(offer) and "14:00" in reply(offer)
