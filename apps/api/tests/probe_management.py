"""Simulate a new test booking on loopback, editing only our own fresh reference."""
import json
import re
import sys
from pathlib import Path
from datetime import date, timedelta
import httpx


def probe(c):
    html = c.get("/").raise_for_status().text
    c.headers["X-Preview"] = re.search(r'name="preview" content="([^"]+)"', html)[1]
    for asset in ("app.js", "style.css", "app.css"):
        assert c.get("/"+asset).raise_for_status().content
    flow = Path(__file__).with_name("fixtures").joinpath("appointment.json").read_text()
    state = None
    log = []
    def send(text):
        nonlocal state
        r = c.post("/api/runtime/test", data=dict(flow_json=flow,state_json=json.dumps(state),text=text))
        data = r.raise_for_status().json()
        state = data["state"]
        answer = data["replies"][-1]["text"]
        log.append(dict(text=text,reply=answer,trace=data["trace"][-1]["note"]))
        return answer

    def api(action="list", **kwargs):
        return c.post("/api/runtime/appointments",json=dict(action=action,**kwargs)).raise_for_status().json()

    def current():
        return next(b for b in api()["bookings"] if b["reference"] == ref)

    today = date.fromisoformat(api()["today"])
    day = today + timedelta(days=7-today.weekday())
    assert "1." in send(f"boss boleh book chemical wash dekat Petaling Jaya {day} petang?")
    assert "held" in send("1")
    ref = re.search(r"BK-[A-Z0-9]{16}", send("confirm"))[0]
    try:
        assert current()["version"] == 1
        target = str(day+timedelta(days=1))
        assert "private BK-" in send(f"boss boleh tukar booking saya ke {target} petang tak?")
        assert "1. 13:00" in send(ref)
        assert "1. 14:30" in send("ada slot lain tak?")
        assert "CONFIRM" in send("yg kedua lah")
        assert "Choose a listed number" in send("9")
        assert "No change made" in send("confirm")
        assert current()["version"] == 1
        assert "CONFIRM" in send("yg pertama")
        assert "Rescheduled" in send("confirm")
        assert current()["date"] == target and current()["start"] == "14:30"
        params = dict(reference=ref, version=2, day=str(day))
        times = api("options",**params)["options"]
        moved = api("reschedule",**params,start=times[0]["start"])
        assert moved["version"] == 3 and moved["date"] == str(day)
        assert times[0]["start"] in send(ref)
        assert "CONFIRM CANCEL" in send("cancel")
        assert "No changes made" in send("jangan cancel dulu")
        assert current()["version"] == 3
        assert "CONFIRM CANCEL" in send("batal "+ref)
        assert "Cancelled" in send("CONFIRM CANCEL")
        record = current()
        assert record["status"] == "cancelled" and record["version"] == 4
        assert times[0]["start"] in send(f"book chemical wash in PJ {day} pagi")
        return json.dumps(dict(source="Synthetic loopback test",turns=log,history=record["events"],
                               finalStatus=record["status"],released=True),indent=2).replace(ref,"[private code]")
    finally:
        item = current()
        if item["status"] == "confirmed":
            api("cancel",reference=ref,version=item["version"])


if __name__ == "__main__":
    with httpx.Client(base_url="http://127.0.0.1:18090",trust_env=False,timeout=45) as client:
        result = probe(client)
        Path(sys.argv[1]).write_text(result,encoding="utf8")
        print("OK: customer move, merchant move, cancellation and released time")
