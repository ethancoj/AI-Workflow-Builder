"""Synthetic multi-turn regressions. Network is replaced at the transport boundary."""
import json

import httpx
import pytest

from runtime import cloud_nlu
from tests.evaluate_industries import EXAMPLES
from tests.test_appointments import flow, send, reply


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "openai")
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    log = []

    def stub(action):
        def request(payload):
            log.append(payload)
            if action == "timeout":
                raise httpx.ReadTimeout("offline")
            content = json.dumps({"action": action, "language": "ms"})
            return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}
        monkeypatch.setattr(cloud_nlu, "request", request)
        return log
    stub("unexpected")
    return stub


@pytest.mark.parametrize("industry", range(4))
@pytest.mark.parametrize("phrase,action,expected", [
    ("wallet kena standby berapa ah", "price", "Harga"),
    ("eh can get someone real to layan me", "human", "staf"),
    ("alamak i forgot what you showed me tadi", "repeat_options", "pilihan tadi"),
    ("sempat ke settle within my lunch break", "later", "minutes"),
    ("alamak time tu i still stuck in class la", "later", "10:30"),
    ("my existing visit tu scrap it pls", "move_request", "CANCEL"),
])
def test_interruption(flow, calls, industry, phrase, action, expected):
    log = calls(action)
    example = EXAMPLES[industry]
    flow["nodes"][1]["data"].update(example)
    service = example["services"].split(",")[0]
    offer = send(flow, f"nak book {service} kat PJ esok pagi")
    assert "09:00" in reply(offer) and not log
    response = send(flow, phrase, offer)
    assert expected in reply(response)
    assert "is held" not in reply(response)
    held = send(flow, "1", response)
    assert ("10:30" if expected == "10:30" else "09:00") + " is held" in reply(held)
    assert "released" in reply(send(flow, "release", held))
    if expected == "minutes":
        assert not log and example["minutes"].split(",")[0] in reply(response)
    else:
        assert len(log) == 1
        feature = json.loads(log[0]["messages"][1]["content"])
        assert feature["optionsShown"] and feature["latest"] == phrase
        assert service not in json.dumps(feature) and "Petaling Jaya" not in json.dumps(feature)


def test_vague_to_booking(flow, calls):
    log = calls("availability")
    state = send(flow, "boss can fit me into your diary ah", send(flow, "hi"))
    assert "Nak servis apa" in reply(state)
    for text in ["Chemical Wash", "PJ", "esok petang"]:
        state = send(flow, text, state)
    assert "13:00" in reply(state)
    assert "13:00 is held" in reply(send(flow, "1", state))
    assert len(log) == 1


@pytest.mark.parametrize("action", ["confirm", "delete", "timeout", "latest"])
def test_invalid_or_unavailable(flow, calls, action):
    log = calls(action)
    result = send(flow, "boss can fit me into your diary ah")
    assert "GPT unavailable" in result["trace"][-1]["note"]
    assert len(log) == 1 and "is held" not in reply(result)


@pytest.mark.parametrize("text", ["call 012-345 6789", "try a@b.com", "alamat rumah saya", "hi",
                                  "book chemical wash esok kat PJ", "12/11", "korang buat apa je"])
def test_bypass(flow, calls, text):
    log = calls("availability")
    result = send(flow, text)
    assert not log
    if "korang" in text:
        assert "Chemical Wash" in reply(result)
