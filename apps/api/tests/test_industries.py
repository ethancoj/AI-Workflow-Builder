import pytest
from tests.test_appointments import flow, send, reply
from tests.evaluate_industries import EXAMPLES, config
from runtime.rojak import run_nlu
from runtime.engine import WorkflowError


@pytest.mark.parametrize("index,phrase,service,end", [
    (0, "servis aircond", "Aircon Service", "10:30"),
    (1, "potong rambut", "Haircut", "09:30"),
    (2, "tukar minyak hitam", "Oil Change", "09:45"),
    (3, "cuci gigi", "Scaling", "09:45"),
])
def test_profile_booking(flow,index,phrase,service,end):
    flow["nodes"][1]["data"].update(EXAMPLES[index])
    ask = send(flow, "nak book "+phrase+" esok pagi")
    offer = send(flow, "sj", ask)
    assert service+" in Subang Jaya" in reply(offer)
    assert "09:00-"+end in reply(offer)
    assert "held" in reply(send(flow,"1",offer))


def test_custom_unseen_merchant(flow):
    flow["nodes"][1]["data"].update(business="Tailor", services="Alterations",minutes="20",
        areas="Bukit Bintang",serviceNames="Alterations = potong seluar",areaNames="Bukit Bintang = bb")
    answer = reply(send(flow,"book potong seluar kat bb esok pagi"))
    assert "Alterations in Bukit Bintang" in answer and "09:00-09:20" in answer


@pytest.mark.parametrize("bad", [
    {"serviceNames":"Haircut = trim\nHair Wash = trim"},
    {"serviceNames":"Haircut = hair wash"},
    {"areaNames":"Subang Jaya = pj"},
    {"serviceNames":"Missing = xyz"},
    {"serviceNames":"Haircut = "},
])
def test_conflicts(bad):
    with pytest.raises(WorkflowError):
        config({**EXAMPLES[1],**bad})


def test_merchant_boundaries():
    salon = config(EXAMPLES[1])
    workshop = config(EXAMPLES[2])
    assert not run_nlu("book potong rambut in sj",workshop)["service"]
    assert not run_nlu("book oil change in jb",salon)["location"]
    assert not run_nlu("book cuci rambut or potong rambut",salon)["service"]
    assert run_nlu("book trim fringe kl",salon)["service"] == "Haircut"


def test_settings_change_invalidates_old_offer(flow):
    data = flow["nodes"][1]["data"]
    data.update(EXAMPLES[1])
    offer = send(flow,"book trim fringe kl esok pagi")
    assert "Haircut in Kuala Lumpur" in reply(offer)
    data["serviceNames"]="Haircut = new wording"
    send(flow,"1",offer,status=422)
