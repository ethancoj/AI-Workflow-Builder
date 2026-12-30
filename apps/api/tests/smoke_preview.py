"""Run with python -m tests.smoke_preview after building the preview."""
import json
import os
import re
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn

from preview import app


@contextmanager
def serve():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 8
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Preview did not start")
                time.sleep(.02)
            with httpx.Client(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}", trust_env=False) as client:
                page = client.get("/").raise_for_status()
                client.headers["X-Preview"] = re.search(r'name="preview" content="([^"]+)"', page.text)[1]
                yield client
        finally:
            server.should_exit = True
            thread.join(5)


def run():
    # Exercise the real clock in the preview interpreter before fixing the test date.
    from runtime.rojak import today_anchor
    from datetime import datetime, timezone, timedelta
    with patch.dict(os.environ, {"DEMO_ANCHOR_DATE": ""}):
        assert today_anchor() == datetime.now(timezone(timedelta(hours=8))).date()
    print("PASS: Malaysia local date without a simulated clock")
    flow = Path(__file__).with_name("fixtures").joinpath("appointment.json").read_text(encoding="utf8")
    calendar = "/api/runtime/appointments"
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "TEST_CALENDAR_DB": str(Path(folder) / "demo.db"),
        "DEMO_ANCHOR_DATE": "2026-11-12", "APPOINTMENT_REPLY_PROVIDER": "rules",
        "APPOINTMENT_LLM_PORT": "", "OPENAI_API_KEY": "",
    }):
        with serve() as client:
            for asset in ("app.js", "app.css", "style.css"):
                assert client.get("/" + asset).raise_for_status().content
            state = None
            for message, expected in [
                ("nak book aircon service kat Petaling Jaya kul 3.30 ptg", "date"),
                ("13/11", "15:30-17:00"), ("1", "is held"), ("confirm", "confirmed"),
            ]:
                data = dict(flow_json=flow, text=message, state_json=json.dumps(state))
                result = client.post("/api/runtime/test", data=data).raise_for_status().json()
                state = result["state"]
                text = result["replies"][-1]["text"]
                if expected == "date":
                    assert "PJ" in text and "15:30" in text and re.search(r"\b(day|date|tarikh|hari)\b", text.lower()), text
                else:
                    assert expected in text, text
                print(message, "->", text.split("Your private")[0].strip())
        with serve() as client:
            def manage(action, **params):
                return client.post(calendar, json=dict(action=action, **params)).raise_for_status().json()

            row, = manage("list")["bookings"]
            assert (row["area"], row["date"], row["start"]) == ("PJ", "2026-11-13", "15:30")
            ref = row["reference"]
            day = "2026-11-16"
            slots = manage("options", reference=ref, version=row["version"], day=day)["options"]
            manage("reschedule", reference=ref, version=row["version"], day=day, start=slots[0]["start"])
            moved, = manage("list")["bookings"]
            assert (moved["date"], moved["start"]) == (day, slots[0]["start"])
            manage("cancel", reference=ref, version=moved["version"])
            assert manage("list")["bookings"][0]["status"] == "cancelled"
            print("PASS: assets, booking, server restart, merchant reschedule and cancellation")


if __name__ == "__main__":
    run()
