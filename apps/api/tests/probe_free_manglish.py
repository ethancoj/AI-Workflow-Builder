"""Scripted live preview conversations. Only request options, never confirm a visit."""
import re
import sys
import json
from pathlib import Path
import httpx
from tests.evaluate_industries import HOME, EXAMPLES

SCENARIOS=[
    (1, [("nak book potong rambut sj monday pagi","09:00-09:30"),
         ("bukan potong rambut, warna rambut pls","Hair Colouring in Subang Jaya"),
         ("yang no 2 tu masih ada tak?","09:30-11:00"),
         ("yg kedua lah","09:30 is held"),("release","Released")]),
    (2, [("book oil change sj monday pg","09:00-09:45"),
         ("sj silap, kat pj","Oil Change in Petaling Jaya"),
         ("ada yg lewat sikit tak","10:30"),
         ("2 boleh?","available now")]),
    (3, [("boleh book cuci gigi monday pg","Scaling"),
         ("kl","Scaling in Kuala Lumpur"),
         ("ptg boleh tak","13:00"),("slot tadi","13:00")]),
    (0, [("book ac service monday ptg kat kl","13:00-14:30"),
         ("jangan book dulu","Nothing is booked")]),
]


def probe(dest):
    logs=[]
    with httpx.Client(base_url="http://127.0.0.1:18090",trust_env=False,timeout=60) as c:
        html=c.get("/").raise_for_status().text
        c.headers["X-Preview"]=re.search(r'name="preview" content="([^"]+)"',html)[1]
        for index,turns in SCENARIOS:
            profile=EXAMPLES[index]
            flow=json.loads((HOME/"fixtures/appointment.json").read_text())
            flow["nodes"][1]["data"].update(profile)
            state=None
            for text,want in turns:
                r=c.post("/api/runtime/test",data=dict(text=text,flow_json=json.dumps(flow),
                    state_json=json.dumps(state))).raise_for_status().json()
                answer=r["replies"][-1]["text"]
                state=r["state"]
                trace=r["trace"][-1]["note"]
                passed=want.casefold() in answer.casefold() or (want=="Released" and want in trace)
                logs.append(dict(industry=profile["industry"],input=text,response=answer,
                                 expected=want,trace=trace,passed=passed))
                dest.write_text(json.dumps(logs,indent=2,ensure_ascii=False),encoding="utf8")
                if not passed:
                    print(text,answer[:120])
    print(sum(x["passed"] for x in logs),"/",len(logs))
    assert all(x["passed"] for x in logs)


if __name__=="__main__":
    probe(Path(sys.argv[1]))
