"""Run against the isolated localhost preview. Uses synthetic input and releases the hold."""
import json
from pathlib import Path
import re
import sys

import httpx


def probe():
    flow = (Path(__file__).parent / "fixtures/appointment.json").read_text()
    turns = []
    state = None
    with httpx.Client(base_url="http://127.0.0.1:18090", trust_env=False, timeout=35) as client:
        html = client.get("/").raise_for_status().text
        client.headers["X-Preview"] = re.search(r'name="preview" content="([^"]+)"', html)[1]
        for text in ("hi", "what services do u have", "chemical wash", "pj", "Monday afternoon", "1", "release"):
            data = dict(flow_json=flow, state_json=json.dumps(state), text=text)
            result = client.post("/api/runtime/test", data=data).raise_for_status().json()
            state = result["state"]
            reply = result["replies"][-1]["text"]
            trace = result["trace"][-1]["note"]
            turns.append(dict(text=text, reply=reply, trace=trace))
            print(text, trace, reply[:85], flush=True)
            if len(sys.argv) > 1:
                Path(sys.argv[1]).write_text(json.dumps(turns, indent=2), encoding="utf8")
    assert "Chemical Wash in PJ" in turns[4]["reply"]
    assert "slot_suggested" in turns[4]["trace"]
    assert "Temporary hold" in turns[5]["trace"] and "Released" in turns[6]["trace"]
    assert any("reply: local Qwen" in r["trace"] or "reply: OpenAI" in r["trace"] for r in turns)


if __name__ == "__main__":
    probe()
