"""Offline acceptance through the runtime endpoint with the cloud route enabled."""
import json

import httpx
import pytest

from runtime import cloud_nlu
from tests.test_appointments import flow, send, reply, REQUEST


@pytest.fixture(autouse=True)
def guard(monkeypatch):
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "openai")
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(cloud_nlu, "request", lambda _: pytest.fail("unexpected cloud call"))


@pytest.mark.parametrize("message,expected", [
    ("slot tadi", "09:00-"), ("yg kedua tu boleh tak?", "Option 2"),
    ("petang je", "13:00-"), ("3pm can?", "15:00-"),
    ("lusa pagi", "2026-11-14"), ("reset", "start fresh"),
    ("wait ah i check first", "take your time"), ("2 units", "multiple units"),
    ("boleh later sikit tak", "10:30-"), ("I prefer 27:99", "What time"),
    ("31/02/2027", "What day"), ("1 or 2", "option"), ("😅", "option"),
])
def test_local_precedence(flow, message, expected):
    s = send(flow, message, send(flow, REQUEST))
    assert expected in reply(s) and "is held" not in reply(s)


def test_oversized_command_cannot_mutate(flow):
    s = send(flow, REQUEST)
    send(flow, "book 1".ljust(2000) + "no wait", s, status=413)
    h = send(flow, "2", s)
    assert "09:30 is held" in reply(h)
    send(flow, "confirm".ljust(2000) + "not yet", h, status=413)
    send(flow, "   ", h, status=422)
    assert "released" in reply(send(flow, "release", h))


@pytest.mark.parametrize("fault", ["429", "503", "timeout", "refusal", "invalid", "truncated", "extra", "unknown"])
def test_provider_failure_keeps_options(flow, monkeypatch, fault):
    calls = []

    def broken(payload):
        calls.append(payload)
        if fault in {"429", "503"}:
            httpx.Response(int(fault), request=httpx.Request("POST", "https://example.invalid")).raise_for_status()
        if fault == "timeout":
            raise httpx.ReadTimeout("offline")
        data = {"action": "confirm" if fault == "unknown" else "latest", "language": "en"}
        if fault == "extra":
            data["bookingAuthorized"] = True
        message = {"content": "bad" if fault == "invalid" else json.dumps(data)}
        if fault == "refusal":
            message["refusal"] = "No"
        return {"choices": [{"finish_reason": "length" if fault == "truncated" else "stop", "message": message}]}

    monkeypatch.setattr(cloud_nlu, "request", broken)
    s = send(flow, "wallet kena standby berapa ah", send(flow, REQUEST))
    assert "GPT unavailable" in s["trace"][-1]["note"]
    assert "09:30 is held" in reply(send(flow, "2", s))
    assert len(calls) == 1
