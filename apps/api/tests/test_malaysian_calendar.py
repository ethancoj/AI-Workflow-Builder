"""Synthetic, fixed-clock booking scenarios through the builder API."""
import pytest

from runtime import rojak
from tests.test_appointments import flow, send, reply
from tests.test_management import manage, book


@pytest.mark.parametrize("phrase,day,clock", [
    ("esok 3:30 petang", "2026-11-13", "15:30"),
    ("esok kul 3.30 ptg", "2026-11-13", "15:30"),
    ("esok pukul 2 setengah petang", "2026-11-13", "14:30"),
    ("13/11/2026 3pm", "2026-11-13", "15:00"),
    ("13/11 pagi", "2026-11-13", None),
    ("13/1 10am", "2027-01-13", "10:00"),
    ("next weekend", "2026-11-21", None),
    ("hujung minggu depan", "2026-11-21", None),
    ("this weekend", "2026-11-14", None),
    ("wed 10.30am", "2026-11-18", "10:30"),
])
def test_clock(flow, phrase, day, clock):
    result = rojak.parse_temporal(phrase)
    assert not result["ambiguityFlags"]
    assert (result["anchorDate"], result["preferredTime"]) == (day, clock)


@pytest.mark.parametrize("phrase", [
    "31/11/2026", "13/11/26", "esok 3pm pagi", "esok 8am petang",
    "esok 3.75 ptg", "esok 3pm 4pm", "esok 14/11/2026",
])
def test_uncertain_input_does_not_offer(flow, phrase):
    result = send(flow, "book chemical wash PJ " + phrase)
    assert "slot_suggested" not in result["trace"][-1]["note"]
    assert "is held" not in reply(send(flow, "1", result))


@pytest.mark.parametrize("phrase,start", [
    ("12pm", "12:00"), ("kul 3.30 ptg", "15:30"), ("3:30 petang", "15:30"),
])
def test_date_supplied_last(flow, phrase, start):
    first = send(flow, "book chemical wash in PJ " + phrase)
    assert start in reply(first)
    offer = send(flow, "13/11", first)
    assert start + "-" in reply(offer)
    hold = send(flow, "1", offer)
    assert start + " is held" in reply(hold)
    send(flow, "confirm", hold)
    row, = manage()["bookings"]
    assert (row["date"], row["start"], row["area"]) == ("2026-11-13", start, "PJ")


def test_time_override_while_collecting_date(flow):
    first = send(flow, "book chemical wash in PJ 3pm")
    offer = send(flow, "13/11 10am", first)
    assert "10:00-11:30" in reply(offer) and "15:00" not in reply(offer)


def test_move_and_cancel_from_different_interfaces(flow):
    ref = book(flow)
    offer = send(flow, "tukar " + ref + " 16/11 kul 3.30 ptg")
    assert "15:30" in reply(offer)
    proposal = send(flow, "1", offer)
    assert manage()["bookings"][0]["date"] == "2026-11-13"
    send(flow, "confirm", proposal)
    row, = manage()["bookings"]
    assert (row["date"], row["start"]) == ("2026-11-16", "15:30")
    manage("cancel", ref, version=row["version"])
    assert manage()["bookings"][0]["status"] == "cancelled"
    assert "15:30" in reply(send(flow, "book chemical wash PJ 16/11 3:30 petang"))


def test_merchant_early_hours_and_closing(flow):
    flow["nodes"][1]["data"]["hours"] = ",".join(["07:00-12:00"] * 7)
    assert "07:30-09:00" in reply(send(flow, "book chemical wash PJ esok 7:30am"))
    assert "slot_suggested" not in send(flow, "book chemical wash PJ esok 11am")["trace"][-1]["note"]
