"""Local HTTP contention check. Uses disposable calendars and synthetic customers."""
import json
import os
import sqlite3
import tempfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tests.smoke_preview import serve


def race(n, operation):
    gate = Barrier(n, timeout=15)

    def submit(i):
        gate.wait()
        return operation(i)

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(submit, range(n)))


def run_round(client, path, n):
    flow = Path(__file__).with_name("fixtures").joinpath("appointment.json").read_text(encoding="utf8")

    def chat(text, state=None):
        return client.post("/api/runtime/test", data={
            "flow_json": flow, "text": text, "state_json": json.dumps(state)
        })

    def list_bookings():
        response = client.post("/api/runtime/appointments", json={"action": "list"})
        return response.raise_for_status().json()["bookings"]

    request = "book Aircon Service in PJ 2026-11-16"
    offers = [chat(request).raise_for_status().json() for _ in range(n)]
    assert all("1. 09:00-10:30" in o["replies"][-1]["text"] for o in offers)
    results = race(n, lambda i: chat("1", offers[i]["state"]).raise_for_status().json())
    winners = [r for r in results if "is held" in r["replies"][-1]["text"]]
    losers = [r for r in results if r["trace"][-1]["note"].startswith("Conflict")]
    assert len(winners) == 1 and len(losers) == n - 1
    assert not list_bookings()
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM chats WHERE slot IS NOT NULL").fetchone()[0] == 1
        states = db.execute("SELECT state FROM chats WHERE slot IS NULL")
        stale = sum(any(option["start"] < "11:00" for option in json.loads(row[0]).get("choices", []))
                    for row in states)
    confirms = race(n, lambda _: chat("confirm", winners[0]["state"]))
    codes = Counter(r.status_code for r in confirms)
    assert codes == {200: 1, 422: n - 1}, codes
    booked, = list_bookings()
    assert booked["status"] == "confirmed" and booked["start"] == "09:00"
    assert len(booked["events"]) == 1

    def edit(i):
        return client.post("/api/runtime/appointments", json={
            "reference": booked["reference"], "version": booked["version"],
            "action": "reschedule" if i % 2 else "cancel", "day": "2026-11-17", "start": "14:00"
        })

    edits = race(n, edit)
    codes = Counter(r.status_code for r in edits)
    assert codes == {200: 1, 409: n - 1}, codes
    current, = list_bookings()
    assert current == next(r.json() for r in edits if r.status_code == 200)
    assert current["version"] == 2 and len(current["events"]) == 2
    with closing(sqlite3.connect(path)) as db:
        slot, = db.execute("SELECT slot FROM chats WHERE confirmed=1").fetchone()
        if current["status"] == "cancelled":
            assert slot is None
        else:
            assert json.loads(slot)["date"] == current["date"] == "2026-11-17"
    return dict(holds=len(winners), conflicts=len(losers), stale_menus=stale,
                confirmed=1, duplicate_rejections=n-1, edits=1, stale_edit_rejections=n-1)


def run(rounds=5, clients=16):
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
        "DEMO_ANCHOR_DATE": "2026-11-12", "APPOINTMENT_REPLY_PROVIDER": "rules",
        "APPOINTMENT_LLM_PORT": "", "OPENAI_API_KEY": "",
    }):
        totals = Counter()
        for i in range(rounds):
            path = Path(tmp) / f"round-{i}.db"
            os.environ["TEST_CALENDAR_DB"] = str(path)
            with serve() as client:
                totals.update(run_round(client, path, clients))
        print(json.dumps(dict(rounds=rounds, clients=clients, totals=totals)))
        assert totals["stale_menus"] == 0


if __name__ == "__main__":
    run()
