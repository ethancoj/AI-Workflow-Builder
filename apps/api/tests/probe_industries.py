"""Check the localhost preview with the same four example catalogues as the UI."""
import re
import sys
import json
from pathlib import Path
import httpx
from tests.evaluate_industries import HOME, EXAMPLES

with httpx.Client(base_url="http://127.0.0.1:18090",trust_env=False,timeout=60) as c:
    html = c.get("/").raise_for_status().text
    c.headers["X-Preview"] = re.search(r'name="preview" content="([^"]+)"', html)[1]
    bundle = c.get("/app.js").raise_for_status().text
    logs = []
    for profile,phrase,minutes in zip(EXAMPLES,["servis aircond","potong rambut","tukar minyak hitam","cuci gigi"],[90,30,45,45]):
        assert profile["business"] in bundle
        flow = json.loads((HOME/"fixtures/appointment.json").read_text())
        flow["nodes"][1]["data"].update(profile)
        state = None
        for text in ["nak book "+phrase+" monday pagi","sj"]:
            r = c.post("/api/runtime/test",data=dict(text=text,flow_json=json.dumps(flow),state_json=json.dumps(state))).raise_for_status().json()
            answer = r["replies"][-1]["text"]
            state = r["state"]
            logs.append(dict(profile=profile["industry"],message=text,response=answer,trace=r["trace"][-1]["note"]))
        assert "in Subang Jaya" in answer and f"09:00-{9+minutes//60:02}:{minutes%60:02}" in answer, answer
    Path(sys.argv[1]).write_text(json.dumps(logs,indent=2),encoding="utf8")
    print("4 profiles, 8 messages. All durations and areas matched.")
