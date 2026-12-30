"""Offline synthetic development comparison. Run from apps/api as a module."""
import json
import os
import sys
import time
from pathlib import Path
from collections import Counter
from runtime import rojak, dialogue
from runtime.appointments import settings

HOME = Path(__file__).resolve().parent
EXAMPLES = json.loads((HOME / "../../web/src/lib/workflow/merchantExamples.json").read_text())
LABELS = dict(book="book_appointment", availability="check_availability", quote="request_quote", general="general_enquiry")


def config(example):
    data = json.loads((HOME/"fixtures/appointment.json").read_text())["nodes"][1]["data"]
    return settings({**data, **example})


def score(rows, method):
    pairs = Counter((r["expected"][0],r[method][0]) for r in rows)
    def f1(label):
        denom = sum(n*((a==label)+(b==label)) for (a,b),n in pairs.items())
        return 2*pairs[label,label]/denom if denom else 0
    return dict(n=len(rows),intent=sum(r["expected"][0]==r[method][0] for r in rows),
                macro_f1=round(sum(map(f1,LABELS.values()))/len(LABELS),4),
                service=sum(r["expected"][1]==r[method][1] for r in rows),
                area=sum(r["expected"][2]==r[method][2] for r in rows),
                exact=sum(r["expected"]==r[method] for r in rows))


def evaluate(dest):
    rows = []
    methods = ["rules","aliases","hybrid"]
    cases = json.loads((HOME/"fixtures/industry_eval.json").read_text())
    for example,(industry,items) in zip(EXAMPLES,cases,strict=True):
        assert industry==example["industry"]
        cfg = config(example)
        base = cfg.model_copy(deep=True)
        base.nlu.serviceAliases = {}
        base.nlu.locationAliases = {}
        for label,message,s,a in items:
            expected = [LABELS[label],cfg.nlu.services[s] if s>=0 else "",cfg.nlu.locations[a] if a>=0 else ""]
            row = dict(industry=industry,message=message,expected=expected)
            for method in methods:
                info = rojak.run_nlu(message,base if method=="rules" else cfg)
                if method=="hybrid":
                    t = time.monotonic()
                    decision,source = dialogue.plan(message,cfg,{})
                    row.update(source=source,decision=decision,seconds=round(time.monotonic()-t,3))
                    dialogue.refine(info,None,cfg,decision)
                row[method] = [info[k] for k in ("intent","service","location")]
            rows.append(row)
        print(industry,len(rows),flush=True)
    assert len(set(r["message"] for r in rows))==len(rows)
    metrics = {group:{m:score([r for r in rows if group in ("All",r["industry"])],m) for m in methods}
               for group in ["All"]+[x["industry"] for x in EXAMPLES]}
    out = dict(scope="AI-authored synthetic development set. Single-turn, four intents. Empty service and area count in exact matching.",
               model="local Qwen3.5-4B Q4_K_M" if os.getenv("APPOINTMENT_LLM_PORT") else "disabled",
               providers=Counter(r["source"] for r in rows),metrics=metrics,rows=rows)
    dest.write_text(json.dumps(out,indent=2),encoding="utf8")
    print(metrics["All"],out["providers"])


if __name__=="__main__":
    evaluate(Path(sys.argv[1]))
