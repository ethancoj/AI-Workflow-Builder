import re
from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI
from fastapi.testclient import TestClient
from merchant_auth import current_merchant_id
from routers.runtime import router
from tests.test_appointments import flow, send, reply, REQUEST


def book(flow, text=REQUEST):
    result = send(flow, "CONFIRM", send(flow, "1", send(flow, text)))
    return re.search(r"BK-[A-Z0-9]{16}", reply(result))[0]


def manage(action="list", ref="", version=1, merchant="A", status=200, **kwargs):
    app = FastAPI()
    app.include_router(router)
    if merchant:
        app.dependency_overrides[current_merchant_id] = lambda: merchant
    with TestClient(app) as c:
        r = c.post("/api/runtime/appointments", json=dict(action=action, reference=ref, version=version, **kwargs))
    assert r.status_code == status, r.text
    return r.json()


def test_merchant_lifecycle(flow):
    ref = book(flow)
    assert manage()["bookings"][0]["reference"] == ref
    assert not manage(merchant="B")["bookings"]
    manage("cancel", ref, merchant="B", status=409)
    manage(merchant=None, status=401)
    assert "not found" in reply(send(flow, ref, merchant="B"))
    for day in ["2026-11-11", "2026-11-31"]:
        manage("reschedule", ref, day=day, start="13:00", status=409)
    day = "2026-11-13"
    choices = manage("options", ref, day=day)["options"]
    assert "09:00" not in [s["start"] for s in choices]
    assert "13:00" in [s["start"] for s in choices]
    moved = manage("reschedule", ref, day=day, start="13:00")
    assert moved["version"] == 2 and moved["start"] == "13:00"
    assert "09:00-10:30" in reply(send(flow, REQUEST))
    manage("cancel", ref, status=409)
    result = manage("cancel", ref, 2)
    assert result["status"] == "cancelled"
    assert [e["action"] for e in result["events"]] == ["confirmed", "rescheduled", "cancelled"]
    manage("cancel", ref, 3, status=409)
    assert "13:00" in reply(send(flow, REQUEST.replace("pagi", "petang")))


def test_chat_move_and_cancel(flow):
    ref = book(flow)
    status = send(flow, ref.lower())
    assert "09:00" in reply(status)
    ask = send(flow, "tukar", status)
    offer = send(flow, "esok petang", ask)
    assert "1. 13:00" in reply(offer)
    proposed = send(flow, "2", offer)
    assert "13:30" in reply(proposed)
    assert manage()["bookings"][0]["start"] == "09:00"
    assert "Rescheduled" in reply(send(flow, "CONFIRM", proposed))
    assert "expired" in reply(send(flow, "CONFIRM", proposed))
    pending = send(flow, ref, send(flow, "cancel my booking"))
    assert "13:30" in reply(pending)
    assert "No change" in reply(send(flow, "CONFIRM", pending))
    assert "No changes" in reply(send(flow, "KEEP", send(flow, "cancel "+ref)))
    assert manage()["bookings"][0]["version"] == 2
    assert "Cancelled" in reply(send(flow, "CONFIRM CANCEL", send(flow, "batal "+ref)))
    assert "cancelled" in reply(send(flow, ref))


def test_concurrent_replacements(flow):
    refs = [book(flow), book(flow, REQUEST.replace("pagi", "petang"))]
    proposals = [send(flow, "1", send(flow, "reschedule "+ref+" 2026-11-16")) for ref in refs]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda p: reply(send(flow, "confirm", p)), proposals))
    assert sum("Rescheduled" in r for r in results) == 1, results
    assert sum("original booking remains" in r for r in results) == 1
    assert sorted(b["date"] for b in manage()["bookings"]) == ["2026-11-13", "2026-11-16"]


def test_customer_stale_after_merchant_edit(flow):
    ref = book(flow)
    prompt = send(flow, "cancel "+ref)
    manage("reschedule", ref, day="2026-11-17", start="10:00")
    assert "changed" in reply(send(flow, "confirm cancel", prompt))
    assert manage()["bookings"][0]["status"] == "confirmed"


def test_read_only_after_visit(flow, monkeypatch):
    ref = book(flow)
    monkeypatch.setenv("DEMO_ANCHOR_DATE", "2026-11-14")
    assert manage()["bookings"][0]["status"] == "past"
    manage("cancel", ref, status=409)
    assert "past" in reply(send(flow, "reschedule "+ref))


def test_switch_after_greeting_and_protect_hold(flow):
    ref = book(flow)
    prompt = send(flow, "tukar booking", send(flow, "hi"))
    assert "private BK-" in reply(prompt)
    assert "Current visit" in reply(send(flow, ref, prompt))
    hold = send(flow, "1", send(flow, REQUEST.replace("pagi", "petang")))
    blocked = send(flow, "cancel "+ref, hold)
    assert "Release" in reply(blocked)
    assert "Released" in send(flow, "release", blocked)["trace"][-1]["note"]


def test_cap_and_blackout(flow):
    flow["nodes"][1]["data"].update(cap="1", blackouts="2026-11-16")
    ref = book(flow)
    assert not manage("options", ref, day="2026-11-16")["options"]
    assert manage("options", ref, day="2026-11-13")["options"]
    manage("reschedule", ref, day="2026-11-13", start="15:00")
    assert "no_available_slot" in send(flow, REQUEST)["trace"][-1]["note"]


def test_recheck_against_active_hold(flow):
    ref = book(flow)
    proposal = send(flow, "1", send(flow, "tukar "+ref+" esok petang"))
    hold = send(flow, "1", send(flow, REQUEST.replace("pagi", "petang")))
    assert "original booking remains" in reply(send(flow, "confirm", proposal))
    send(flow, "release", hold)
    assert manage()["bookings"][0]["start"] == "09:00"
