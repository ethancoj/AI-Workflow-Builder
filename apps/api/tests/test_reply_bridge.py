"""Offline API and OpenAI wire-contract tests. No real credentials or network."""
import json
import httpx
import pytest

from tests.test_appointments import REQUEST, flow, reply, send
from runtime.services import LiveServices


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "unit-test-only")
    monkeypatch.setenv("RUNTIME_LLM_MODEL", "test-deployment")
    calls = []

    async def intercept(self, request):
        calls.append(request)
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer unit-test-only"
        body = json.loads(request.content)
        field = json.loads(body["messages"][-1]["content"])["ask"]
        text = {"location": "Which area should we come to?", "date": "Which day suits you best?",
                "service": "What service would you like?", "welcome": "How can I help you today?"}[field]
        return httpx.Response(200, json={"id":"test","created":0,"object":"chat.completion",
            "model":"test-deployment","choices":[{"index":0,"finish_reason":"stop",
            "message":{"role":"assistant","content":text}}]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", intercept)
    return calls


def test_openai_wire(flow, provider):
    first = send(flow, "book chemical wash, call me 0123456789")
    assert "Which area should we come to?" in reply(first)
    assert "reply: OpenAI / location" in first["trace"][-1]["note"]
    second = send(flow, "PJ", first)
    assert "Which day suits you best?" in reply(second)
    assert "Chemical Wash in PJ" in reply(second)
    offer = send(flow, "esok pagi", second)
    hold = send(flow, "1", offer)
    assert "confirmed" in reply(send(flow, "confirm", hold))
    assert len(provider) == 2
    for request in provider:
        body = json.loads(request.content)
        assert body["model"] == "test-deployment" and body["store"] is False
        assert "0123456789" not in str(body)
        assert first["state"]["appointmentTicket"] not in str(body)
        assert "Chemical Wash" not in str(body)


@pytest.mark.parametrize("draft", ["Confirmed for tomorrow!", "Which area? RM100", "Which day suits you?",
                                    "Give me your location and credit card?", "Are you in Klang?",
                                    "Can we confirm this area?", "", "Where are you? What day?"])
def test_block_wrong_question(flow, monkeypatch, draft):
    async def bad(*args, **kwargs):
        return draft
    monkeypatch.setattr(LiveServices, "reply", bad)
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "local")
    result = send(flow, "book chemical wash")
    assert "rejected draft" in result["trace"][-1]["note"]
    assert "Which area" in reply(result)


def test_outage_preserves_ticket(flow, monkeypatch):
    async def fail(*args, **kwargs):
        raise TimeoutError("private detail")
    monkeypatch.setattr(LiveServices, "reply", fail)
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "local")
    result = send(flow, "book chemical wash esok pagi")
    assert "provider unavailable" in result["trace"][-1]["note"]
    assert "private detail" not in str(result)
    assert "Chemical Wash in PJ" in reply(send(flow, "PJ", result))


def test_no_key(flow, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "openai")
    assert "missing key" in send(flow, "hi")["trace"][-1]["note"]


def test_no_generation_on_business_facts(flow, provider):
    offer = send(flow, REQUEST)
    price = send(flow, "berapa harga ya", offer)
    held = send(flow, "2", price)
    send(flow, "release", held)
    assert not provider


def test_catalogue_then_area_retains_both_entities(flow, provider, monkeypatch):
    from runtime import dialogue
    def plan(message, cfg, state):
        action = "coverage" if message.lower() == "pj" else "services"
        return dict(action=action, language="en"), "stub"
    monkeypatch.setattr(dialogue, "plan", plan)
    menu = send(flow, "what services do u have")
    choice = send(flow, "chemical wash", menu)
    area = send(flow, "pj", choice)
    assert "Chemical Wash in PJ" in reply(area) and "day" in reply(area)
    offer = send(flow, "esok petang", area)
    assert "13:00-14:30" in reply(offer)
    assert "released" in reply(send(flow, "release", send(flow, "1", offer)))
    assert len(provider) == 3


@pytest.mark.parametrize("field,draft", [
    ("date", "Hari apa yang sesuai untuk temujanji?"),
    ("date", "Tarikh apa yang sesuai untuk janji temu?"),
    ("service", "Nak tanya servis apa yang anda perlukan?"),
    ("welcome", "Apa yang anda ingin tahu?"),
])
def test_malay_followup_replay(field, draft):
    from runtime.reply_bridge import safe_question
    plan = {"ask": field, "language": "ms"}
    assert safe_question(draft, plan) == draft
    assert safe_question(draft, dict(plan, ask="location")) is None
    assert safe_question(draft, dict(plan, language="en")) is None
    for suffix in (" esok", " RM100", " sudah disahkan", " dan lokasi"):
        assert safe_question(draft[:-1] + suffix + "?", plan) is None


def test_date_question_from_live_draft():
    from runtime.reply_bridge import safe_question
    plan = {"ask": "date", "language": "en"}
    question = "What date are you looking at?"
    assert safe_question(question, plan) == question
    assert safe_question(question, dict(plan, ask="time")) is None
    assert safe_question(question, dict(plan, language="ms")) is None
    assert safe_question("What date are you looking at, Friday at 3pm?", plan) is None
    assert safe_question("What date are you looking at, booking confirmed?", plan) is None
