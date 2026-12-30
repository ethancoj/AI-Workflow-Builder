"""AI-written Manglish regressions against the test chat endpoint, no live calls."""
import pytest

from tests.test_appointments import flow, send, reply
from tests.evaluate_industries import EXAMPLES

BASE = "nak book Chemical Wash PJ esok petang"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("APPOINTMENT_REPLY_PROVIDER", "rules")
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "rules")
    monkeypatch.setenv("OPENAI_API_KEY", "")


@pytest.mark.parametrize("phrase,expected", [
    ("PJ tak jadi, tukar Subang boleh?", "Chemical Wash in Subang on 2026-11-13:\n1. 13:00"),
    ("eh sorry i mean Klang not PJ", "Chemical Wash in Klang"),
    ("eh bukan chemical wash, aircon service je", "Aircon Service in PJ on 2026-11-13:\n1. 13:00-14:00"),
    ("chemical wash tak jadi, gas top-up je", "Gas Top-Up in PJ on 2026-11-13:\n1. 13:00-13:45"),
    ("bukan esok, lusa petang boleh?", "2026-11-14:\n1. 13:00"),
    ("esok tak boleh la, lusa same time can?", "2026-11-14:\n1. 13:00"),
    ("petang tak boleh, pagi je", "2026-11-13:\n1. 09:00"),
    ("eh jap change to Klang and lusa pagi", "Klang on 2026-11-14:\n1. 09:00"),
    ("i mean 3pm not 2pm", "15:00-16:30"),
    ("bukan PJ, kat Klang, bukan esok, lusa pagi", "Klang on 2026-11-14:\n1. 09:00"),
])
def test_replace(flow, phrase, expected):
    result = send(flow, phrase, send(flow, BASE))
    assert expected in reply(result) and "is held" not in reply(result)


@pytest.mark.parametrize("phrase,question,answer,expected", [
    ("bukan Chemical Wash", "Which service", "Gas Top-Up", "Gas Top-Up in PJ"),
    ("salah servis la", "Which service", "Aircon Service", "Aircon Service in PJ"),
    ("actually PJ or Klang ah", "Which area", "Klang", "in Klang"),
    ("eh silap tukar tempat boleh?", "Which area", "Subang", "in Subang"),
    ("eh salah la bukan esok", "Which other date", "lusa", "2026-11-14:\n1. 13:00"),
    ("bukan petang", "What other time", "pagi", "2026-11-13:\n1. 09:00"),
    ("change to Melaka instead", "Which service or area", "Klang", "in Klang"),
])
def test_withdraw_then_repair(flow, phrase, question, answer, expected):
    result = send(flow, phrase, send(flow, BASE))
    assert question in reply(result)
    for old in ("1", "BOOK 2"):
        result = send(flow, old, result)
        assert question in reply(result) and "is held" not in reply(result)
    result = send(flow, answer, result)
    assert expected in reply(result)
    assert "is held" in reply(send(flow, "1", result))


@pytest.mark.parametrize("example", EXAMPLES)
def test_multi_industry(flow, example):
    flow["nodes"][1]["data"].update(example)
    first, second = example["services"].split(", ")[:2]
    minutes = example["minutes"].split(", ")[1]
    s = send(flow, f"nak book {first} PJ esok pagi")
    for phrase, expected in [
        (f"eh bukan {first}, {second} je", second),
        ("PJ tak jadi, kat subang", "Subang Jaya"),
        ("yang tadi tu service apa ya", second),
        ("berapa lama", minutes),
        ("berapa", "Harga"),
        ("which area again", "Subang Jaya"),
        ("slot tadi", "09:30"),
        ("2", "09:30 is held"),
        ("eh i want 3 instead", "10:00 is held"),
        ("release", "released"),
    ]:
        s = send(flow, phrase, s)
        assert expected in reply(s), (phrase, reply(s))


def test_direct_correction_does_not_need_gpt(flow, monkeypatch):
    from runtime import cloud_nlu
    monkeypatch.setenv("APPOINTMENT_NLU_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "offline")
    monkeypatch.setattr(cloud_nlu, "request", lambda _: pytest.fail("unexpected request"))
    s = send(flow, BASE)
    for msg in ["eh bukan PJ", "1", "Klang", "which area again", "tak jadi 3pm, 4pm boleh"]:
        s = send(flow, msg, s)
    assert "16:00" in reply(s) and "Klang" in reply(s)


@pytest.mark.parametrize("phrase,answer,expected", [
    ("bukan PJ, lusa pagi instead", "Klang", "Klang on 2026-11-14:\n1. 09:00"),
    ("bukan chemical wash, kat Klang", "Gas Top-Up", "Gas Top-Up in Klang"),
    ("bukan esok, kat Subang pagi", "lusa", "Subang on 2026-11-14:\n1. 09:00"),
])
def test_keep_partial_edits(flow, phrase, answer, expected):
    s = send(flow, phrase, send(flow, BASE))
    assert "is held" not in reply(s)
    s = send(flow, answer, s)
    assert expected in reply(s)


def test_finish_time_question_is_not_selection(flow):
    s = send(flow, BASE)
    for msg, end in [("yang kedua tu habis pukul berapa?", "15:00"),
                     ("option 1 ends what time?", "14:30")]:
        s = send(flow, msg, s)
        assert end in reply(s) and "Nothing is reserved" in reply(s)
    assert "13:30 is held" in reply(send(flow, "2", s))
