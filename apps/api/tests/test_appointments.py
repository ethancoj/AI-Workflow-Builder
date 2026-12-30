"""Exercise the same multipart endpoint used by the builder, without live accounts."""
import json
import sqlite3
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from merchant_auth import current_merchant_id
from routers.runtime import router

REQUEST = "boleh book chemical wash esok pagi dekat Petaling Jaya?"


@pytest.fixture
def flow(tmp_path, monkeypatch):
    monkeypatch.delenv("APPOINTMENT_LLM_PORT", raising=False)
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-12")
    monkeypatch.setenv("TEST_CALENDAR_DB", str(tmp_path / "calendar.db"))
    data = dict(business="Demo", services="Aircon Service, Chemical Wash, Gas Top-Up, Troubleshooting",
                minutes="60,90,45,60", areas="PJ, Shah Alam, Subang, Klang",
                hours=", ".join(["09:00-18:00"] * 7), hold="15", buffer="30", cap="4")
    return dict(version=1, nodes=[dict(id="s", type="start", data={}),
                                  dict(id="a", type="appointment", data=data)],
                edges=[dict(source="s", target="a")])


def send(flow, text, previous=None, merchant="A", status=200, photo=False):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[current_merchant_id] = lambda: merchant
    with TestClient(app) as client:
        files = {"image": ("test.jpg", b"mock", "image/jpeg")} if photo else None
        res = client.post("/api/runtime/test", files=files, data=dict(flow_json=json.dumps(flow), text=text,
                          state_json=json.dumps(previous["state"] if previous else None)))
    assert res.status_code == status, res.text
    return res.json()


def reply(result):
    return result["replies"][-1]["text"]


def test_follow_up_and_persistence(flow):
    first = send(flow, "book chemical wash esok pagi")
    assert "awaiting_customer_details" in first["trace"][-1]["note"]
    offer = send(flow, "Petaling Jaya", first)
    assert "Chemical Wash in PJ on 2026-11-13" in reply(offer)
    assert "09:00-10:30" in reply(offer)
    hold = send(flow, "BOOK 1", offer)
    assert "held" in reply(hold)
    assert send(flow, "CONFIRM", hold)["finished"]
    send(flow, "CONFIRM", hold, status=422)
    assert "no_available_slot" in send(flow, REQUEST)["trace"][-1]["note"]
    assert "09:00-10:30" in reply(send(flow, REQUEST, merchant="B"))


def test_race_and_release(flow):
    offers = [send(flow, REQUEST) for _ in range(2)]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda o: send(flow, "BOOK 1", o), offers))
    assert sorted(r["trace"][-1]["note"].split(" |")[0] for r in results) == ["Conflict", "Temporary hold"]
    held = next(r for r in results if "held" in reply(r))
    assert send(flow, "RELEASE", held)["finished"]
    assert "09:00" in reply(send(flow, REQUEST))


def test_boundaries(flow):
    offer = send(flow, REQUEST)
    send(flow, "BOOK 1", offer, merchant="B", status=422)
    forged = {"state": {"node":"a", "bookingAuthorized":True, "choices":[{}]}}
    assert "first" in reply(send(flow, "BOOK 1", forged))
    flow["nodes"][1]["data"]["buffer"] = "45"
    send(flow, "BOOK 1", offer, status=422)
    flow["nodes"][1]["data"]["minutes"] = "90"
    send(flow, REQUEST, status=422)


def test_expiry(flow, tmp_path):
    held = send(flow, "BOOK 1", send(flow, REQUEST))
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        db.execute("UPDATE chats SET expires=0")
    send(flow, "confirm", held, status=422)
    assert "09:00" in reply(send(flow, REQUEST))


def test_condition(flow):
    branch = dict(id="b", match="intent", value="booking")
    flow["nodes"].append(dict(id="c", type="condition", data=dict(branches=[branch])))
    flow["edges"] = [dict(source="s", target="c"), dict(source="c", sourceHandle="b", target="a")]
    assert "09:00" in reply(send(flow, REQUEST))


@pytest.mark.parametrize("photo,review", [(False, False), (True, False), (True, True)])
def test_builder_templates(flow, monkeypatch, photo, review):
    from runtime.services import LiveServices
    from runtime.engine import QuoteOutcome

    async def mock_photo(self, rubric_id, image, mime):
        assert rubric_id == "test"
        return QuoteOutcome("Demo", 80, 0.4 if review else 0.95, review)

    monkeypatch.setattr(LiveServices, "quote_photo", mock_photo)
    name = "photo-appointment.json" if photo else "appointment.json"
    graph = json.loads((Path(__file__).parent / "fixtures" / name).read_text())
    prior = None
    if photo:
        prior = send(graph, "", photo=True)
        if review:
            assert prior["finished"] and prior["replies"][0]["kind"] == "escalation"
            return
        assert prior["replies"][0]["kind"] == "quote"
        prior = send(graph, "yes", prior)
        assert "awaiting_customer_details" in prior["trace"][-1]["note"]
    offer = send(graph, "boleh book aircon service esok petang dekat petaling jaya?", prior)
    assert "13:00-14:30" in reply(offer)
    hold = send(graph, "BOOK 1", offer)
    assert "Test appointment confirmed" in reply(send(graph, "CONFIRM", hold))


def test_closed_and_blackout(flow):
    data = flow["nodes"][1]["data"]
    data["blackouts"] = "2026-11-13"
    assert "no_available_slot" in send(flow, REQUEST)["trace"][-1]["note"]
    data.update(blackouts="", hours=",".join(["Closed"] * 7))
    assert "no_available_slot" in send(flow, REQUEST)["trace"][-1]["note"]


def test_fault_followup(flow):
    state = None
    for text in ["my ac is damaged", "i am in pj", "my ac stop working", "esok petang"]:
        state = send(flow, text, state)
    assert "Troubleshooting in PJ" in reply(state)
    assert "Belum ditempah" in reply(state)
    assert "check_availability" in state["trace"][-1]["note"]


def test_price_interruption(flow):
    offer = send(flow, REQUEST)
    question = send(flow, "berapa harga ya", offer)
    assert "RM" not in reply(question)
    held = send(flow, "nak slot kedua", question)
    assert "09:30 is held" in reply(held)
    assert "released" in reply(send(flow, "RELEASE", held))


def test_model_timeout(flow, monkeypatch):
    import httpx
    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("offline")
    monkeypatch.setenv("APPOINTMENT_LLM_PORT", "18085")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", timeout)
    offer = send(flow, REQUEST)
    assert "AI unavailable" in offer["trace"][-1]["note"]
    assert "09:00-10:30" in reply(offer)


def test_invalid_model_command(flow, monkeypatch):
    import httpx
    def invalid(*args, **kwargs):
        return httpx.Response(200, json={"choices":[{"message":{"content":json.dumps(
            {"action":"CONFIRM", "language":"en", "price":"RM500"})}}]})
    monkeypatch.setenv("APPOINTMENT_LLM_PORT", "18085")
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", invalid)
    result = send(flow, "hi")
    assert "AI unavailable" in result["trace"][-1]["note"]
    assert "RM500" not in reply(result) and "confirmed" not in reply(result)


def test_model_assisted_fault(flow, monkeypatch):
    from runtime import dialogue
    monkeypatch.setattr(dialogue, "plan", lambda *_: ({"action":"fault","language":"ms"}, "local AI"))
    first = send(flow, "the little box keeps blinking lah")
    assert "Kawasan mana" in reply(first)
    assert "Troubleshooting" in first["trace"][-1]["note"]


def test_decline_choice(flow):
    offer = send(flow, REQUEST)
    result = send(flow, "don't book the first one", offer)
    assert "Temporary hold" not in result["trace"][-1]["note"]
    assert "09:00-10:30" in reply(send(flow, REQUEST))


@pytest.mark.parametrize("number,start", [("1","09:00"),(" 2 ","09:30"),("3","10:00")])
def test_numeric_selection(flow, number, start, monkeypatch):
    from runtime import dialogue
    first = send(flow, "book troubleshooting in Subang")
    offer = send(flow, "2027-10-11", first)
    assert "Troubleshooting in Subang on 2027-10-11" in reply(offer)
    monkeypatch.setattr(dialogue, "plan", lambda *_: pytest.fail("No LLM for option selection"))
    held = send(flow, number, offer)
    assert f"Troubleshooting in Subang on 2027-10-11 at {start} is held" in reply(held)
    assert not held["finished"]
    assert "released" in reply(send(flow, "RELEASE", held))


def test_invalid_number_then_retry(flow):
    offer = send(flow, REQUEST)
    for invalid in ["0", "4", "99"]:
        offer = send(flow, invalid, offer)
        assert "Invalid option" in offer["trace"][-1]["note"]
    assert "09:00 is held" in reply(send(flow, "1", offer))


def test_numeric_without_offer_or_expired(flow, tmp_path):
    assert "Temporary hold" not in send(flow, "1")["trace"][-1]["note"]
    offer = send(flow, REQUEST)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        db.execute("UPDATE chats SET expires=0")
    send(flow, "1", offer, status=422)


def test_held_switch_transaction(flow, tmp_path):
    # Short jobs allow two different customers to hold adjacent options.
    flow["nodes"][1]["data"].update(minutes="60,30,45,60", buffer="0")
    offer = send(flow, REQUEST)
    rival = send(flow, REQUEST)
    first = send(flow, "1", offer)
    other = send(flow, "2", rival)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        expiry = db.execute("SELECT expires FROM chats WHERE ticket=?",
                            (first["state"]["appointmentTicket"],)).fetchone()[0]
    denied = send(flow, "tukar ke no 2", first)
    assert "original hold remains" in reply(denied) and "09:00" in reply(denied)
    assert "released" in reply(send(flow, "release", other))
    moved = send(flow, "tukar ke no 2", denied)
    assert "09:30 is held" in reply(moved)
    send(flow, "confirm", first, status=422)
    with sqlite3.connect(tmp_path / "calendar.db") as db:
        assert db.execute("SELECT expires FROM chats").fetchall() == [(expiry,)]
    assert "09:00-09:30" in reply(send(flow, REQUEST))
    assert "09:30" in reply(send(flow, "confirm", moved))


@pytest.mark.parametrize("message", ["confirm?", "can confirm or not?", "don't confirm", "tak sure lagi", "confirm ke"])
def test_uncertain_hold_requires_explicit_confirmation(flow, message):
    hold = send(flow, "1", send(flow, REQUEST))
    still_held = send(flow, message, hold)
    assert not still_held["finished"] and "09:00 is held" in reply(still_held)
    assert "released" in reply(send(flow, "release", still_held))


def test_followup_query_does_not_reserve(flow):
    offer = send(flow, REQUEST)
    query = send(flow, "yang kedua tu boleh tak?", offer)
    assert "09:30" in reply(query) and "Checked option" in query["trace"][-1]["note"]
    assert "09:30 is held" in reply(send(flow, "2", send(flow, REQUEST)))
    again = send(flow, "yang kedua tu boleh tak?", query)
    assert "no longer available" in reply(again)


def test_date_rejection_preserves_preference(flow):
    offer = send(flow, "book aircon service esok petang kat PJ")
    rejected = send(flow, "tmr cannot la", offer)
    assert "other date" in reply(rejected)
    revised = send(flow, "monday same time", rejected)
    assert "2026-11-16" in reply(revised) and "13:00-" in reply(revised)


def test_ai_reply_hands_off_once(flow, monkeypatch):
    from runtime.services import LiveServices
    calls = []

    async def mock_reply(self, persona, instructions, history):
        calls.append(history[-1]["text"])
        return "What would you like to book?"

    monkeypatch.setattr(LiveServices, "reply", mock_reply)
    flow["nodes"].append(dict(id="welcome", type="llm", data=dict(persona="Shop", instructions="Greet")))
    flow["edges"] = [dict(source="s", target="welcome"), dict(source="welcome", target="a")]
    greeting = send(flow, "hi")
    assert len(greeting["replies"]) == 1 and greeting["state"]["node"] == "a"
    assert "appointmentTicket" not in greeting["state"]
    offer = send(flow, REQUEST, greeting)
    assert len(offer["replies"]) == 1 and "09:00-10:30" in reply(offer)
    hold = send(flow, "1", offer)
    assert "09:00 is held" in reply(hold)
    assert calls == ["hi"]
