"""Author-written development scenarios, kept apart from the evaluation fixture."""
import pytest
from tests.test_appointments import flow, send, reply
from tests.evaluate_industries import EXAMPLES, config
from runtime.rojak import run_nlu


@pytest.mark.parametrize("i,text,expected",[
 (1,"can pencil me in for a trim fringe tmr","book_appointment"),
 (2,"whats the damage for oil service boss","request_quote"),
 (0,"can squeeze me in after lunch ah","check_availability"),
 (3,"any room for scaling tmrw?","check_availability"),
 (2,"berapa ringgit tukar tayar","request_quote"),
 (1,"haircut brp ye","request_quote"),
 (0,"ac service brp lama","general_enquiry"),
 (2,"how long does an oil change take","general_enquiry"),
 (1,"don't pencil me in yet","check_availability"),
 (3,"scaling got vacancy ah?","check_availability"),
 (1,"u all do what ya","general_enquiry"),
 (0,"jgn book dulu just checking","check_availability"),
 (1,"boleh buat booking tak, potong rambut","book_appointment"),
 (2,"tukar minyak hitam cost how much","request_quote"),
 (3,"any openings left for check gigi","check_availability"),
 (0,"how much time for chemical wash","general_enquiry"),
])
def test_single_turn(i,text,expected):
    assert run_nlu(text,config(EXAMPLES[i]))["intent"] == expected


BASE="nak book potong rambut sj esok pg"
@pytest.mark.parametrize("turns,expected",[
 ([BASE,"bukan haircut, nak cuci rambut"],"Hair Wash in Subang Jaya"),
 ([BASE,"bukan potong rambut, warna rambut pls"],"Hair Colouring in Subang Jaya"),
 ([BASE,"actually kl bukan sj"],"Haircut in Kuala Lumpur"),
 ([BASE,"sj silap, kat pj"],"Haircut in Petaling Jaya"),
 ([BASE,"xlater","slot tadi"],"Haircut in Subang Jaya"),
 ([BASE,"ptg boleh tak"],"13:00"),
 ([BASE,"lusa pagi pulak"],"2026-11-14"),
 ([BASE,"berapa lama eh","yg kedua lah"],"09:30 is held"),
 ([BASE,"yang no 2 tu masih ada tak?"],"09:30"),
 ([BASE,"2 boleh?","yg kedua"],"09:30 is held"),
 ([BASE,"hold on i ask my mum first","1"],"09:00 is held"),
 ([BASE,"ada yg lewat sikit tak"],"10:30"),
 ([BASE,"eh bukan sj","kl"],"Haircut in Kuala Lumpur"),
 (["nak book haircut esok","kat sj je"],"Haircut in Subang Jaya"),
 (["boleh book haircut","sj","tmr ptg"],"13:00"),
 (["nak book haircut esok pagi","brp lama?","sj"],"Haircut in Subang Jaya"),
 (["nak book haircut esok pagi","sj","eh nak kat kl instead"],"Haircut in Kuala Lumpur"),
 (["nak book haircut or cuci rambut kat sj esok pagi"],"Which service"),
 (["book potong rambut kat pj or sj esok"],"Which area"),
 (["boleh book gunting rambut sj esok kul 2 ptg"],"14:00"),
 (["book potong rambut sj tmr 2.30pm"],"14:30"),
 (["book haircut sj esok pg","eh tukar ke ptg","1"],"13:00 is held"),
])
def test_turns(flow,turns,expected):
    flow["nodes"][1]["data"].update(EXAMPLES[1])
    state=None
    for t in turns:
        state=send(flow,t,state)
    assert expected in reply(state),reply(state)


@pytest.mark.parametrize("msg",["2?", "not 2", "2 or 3", "option 1 boleh tak?", "2 pax", "jangan ambil no 1", "maybe 3"])
def test_no_accidental_hold(flow,msg):
    flow["nodes"][1]["data"].update(EXAMPLES[1])
    result=send(flow,msg,send(flow,BASE))
    assert "Temporary hold" not in result["trace"][-1]["note"]


@pytest.mark.parametrize("text",[
    "confirm ke?", "jangan confirm", "not confirmed yet right?", "tak confirm lagi",
    "kalau confirm ada deposit tak", "release?", "boleh cancel ke?", "confirm 2 instead?",
])
def test_question_during_hold(flow,text):
    flow["nodes"][1]["data"].update(EXAMPLES[1])
    hold=send(flow,"1",send(flow,BASE))
    result=send(flow,text,hold)
    assert not result["finished"]
    assert "BK-" not in reply(result)
    assert "Released" in send(flow,"release",result)["trace"][-1]["note"]


@pytest.mark.parametrize("text",["book 1","2","confirm","yg pertama"])
def test_withdrawn_options_not_reusable(flow,text):
    flow["nodes"][1]["data"].update(EXAMPLES[1])
    cleared=send(flow,"jangan book dulu",send(flow,BASE))
    attempt=send(flow,text,cleared)
    assert "Temporary hold" not in attempt["trace"][-1]["note"]
    assert "BK-" not in reply(attempt)


@pytest.mark.parametrize("phrase,expected",[("urgent","high"),("tak urgent","normal"),("not urgent","normal"),("nonurgent","normal")])
def test_priority(phrase,expected):
    assert run_nlu(phrase,config(EXAMPLES[1]))["urgency"]==expected


def test_facility_interruption(flow):
    flow["nodes"][1]["data"].update(EXAMPLES[1])
    answer=send(flow,"kat sj ada parking tak?",send(flow,BASE))
    assert "facility details" in reply(answer)
    assert "09:00 is held" in reply(send(flow,"1",answer))


def test_merchant_limit():
    assert not run_nlu("nak cek brek",config(EXAMPLES[1]))["service"]
    assert run_nlu("nak cek brek",config(EXAMPLES[2]))["service"]=="Brake Inspection"
