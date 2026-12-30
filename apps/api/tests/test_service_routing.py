"""Disambiguate catalogue terms and actions on existing bookings."""
import pytest

from tests.evaluate_industries import EXAMPLES
from tests.test_appointments import flow, send, reply
from tests.test_management import book, manage


@pytest.mark.parametrize("text,service", [
    ("book an oil change appointment at PJ tomorrow", "Oil Change"),
    ("nak booking tukar tayar kat KL esok", "Tyre Replacement"),
    ("booking tukar minyak enjin PJ esok", "Oil Change"),
    ("book change tyres appointment at KL tomorrow", "Tyre Replacement"),
])
def test_service_change_is_not_rescheduling(flow, text, service):
    flow["nodes"][1]["data"].update(EXAMPLES[2])
    response = send(flow, text)
    assert service in reply(response) and "09:00-" in reply(response)
    assert "manageTicket" not in response["state"]


def test_merchant_defined_alias(flow):
    flow["nodes"][1]["data"].update(services="Alterations", minutes="45",
                                   serviceNames="Alterations = tukar zip")
    result = send(flow, "booking tukar zip PJ esok")
    assert "Alterations in PJ" in reply(result)


@pytest.mark.parametrize("command", [
    "can i shift my appointment", "change my oil change appointment",
    "tukar tarikh booking tukar tayar", "i need to cancel my visit",
    "batalkan janji temu", "cancel my oil change booking",
])
def test_explicit_management_still_asks_for_code(flow, command):
    flow["nodes"][1]["data"].update(EXAMPLES[2])
    result = send(flow, command)
    assert "private BK-" in reply(result)
    assert "manageTicket" in result["state"]


def test_cancel_service_containing_change_requires_separate_confirmation(flow):
    flow["nodes"][1]["data"].update(EXAMPLES[2])
    ref = book(flow, "book oil change PJ esok pagi")
    pending = send(flow, "cancel oil change appointment " + ref)
    assert "CONFIRM CANCEL" in reply(pending)
    assert manage()["bookings"][0]["status"] == "confirmed"
    send(flow, "keep", pending)
    assert manage()["bookings"][0]["status"] == "confirmed"
