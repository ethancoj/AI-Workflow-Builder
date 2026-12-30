"""Paired single-turn evaluation. Provide an extracted V9 rojak.py as v9rules.py on PYTHONPATH."""
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from statistics import median
from difflib import SequenceMatcher

from runtime import dialogue, rojak
from tests.evaluate_industries import config, EXAMPLES, HOME, LABELS, score

SOURCE=HOME/"fixtures/manglish_v10.json"
ARMS=("v9_rules","v10_rules","v9_hybrid","v10_hybrid")


def norm(text):
    return re.sub(r"[\W_]+"," ",text.casefold()).strip()


def audit():
    cases=json.loads(SOURCE.read_text(encoding="utf8"))
    messages=[norm(c["message"]) for c in cases]
    assert len(set(messages))==len(cases)==80
    assert Counter((c["industry"],c["intent"]) for c in cases)==Counter({
        (e["industry"],label):5 for e in EXAMPLES for label in LABELS.values()})
    prior=[norm(x[1]) for _,rows in json.loads((HOME/"fixtures/industry_eval.json").read_text()) for x in rows]
    dev=[p.read_text(encoding="utf8") for p in HOME.glob("test_*.py")]
    quotes=[norm(q) for src in dev for q in re.findall(r'"([^"\n]{5,})"',src)]
    pool=set(prior+quotes)
    overlap=set(messages)&pool
    near=sum(any(SequenceMatcher(None,m,q).ratio()>=.90 for q in pool if abs(len(q)-len(m))<=len(m)*.25) for m in messages)
    return cases,dict(sha256=hashlib.sha256(SOURCE.read_bytes()).hexdigest(),normalized_duplicates=0,
        exact_dev_matches=len(overlap),approx_dev_matches=near,
        scope="V9 industry_eval and double-quoted strings in API test_*.py, normalized character similarity >=0.90 including exact matches")


def metrics(rows,arm):
    stats=score(rows,arm)
    stats.update(by_intent={k:sum(r[arm][0]==k and r["expected"][0]==k for r in rows) for k in LABELS.values()})
    for i,k in [(1,"service"),(2,"area")]:
        stats[k+"_present"]=sum(bool(r["expected"][i]) for r in rows)
        stats[k+"_recalled"]=sum(bool(r["expected"][i]) and r[arm][i]==r["expected"][i] for r in rows)
        stats[k+"_invented"]=sum(not r["expected"][i] and bool(r[arm][i]) for r in rows)
    return stats


def run(path):
    import v9rules
    assert os.environ.get("APPOINTMENT_LLM_PORT")
    cases,checks=audit()
    configs={e["industry"]:config(e) for e in EXAMPLES}
    checkpoint=path.with_suffix(".partial")
    rows=json.loads(checkpoint.read_text(encoding="utf8")) if checkpoint.exists() else []
    for old,c in zip(rows,cases):
        assert old["industry"]==c["industry"] and old["message"]==c["message"]
        assert old["expected"]==[c[k] for k in ("intent","service","area")]
    assert len(rows)<=len(cases)
    for c in cases[len(rows):]:
        cfg=configs[c["industry"]]
        assert c["area"] in ["",*cfg.nlu.locations] and c["service"] in ["",*cfg.nlu.services]
        msg=c["message"]
        t=time.monotonic()
        decision,provider=dialogue.plan(msg,cfg,{})
        row=dict(message=msg,industry=c["industry"],expected=[c["intent"],c["service"],c["area"]],
                 seconds=round(time.monotonic()-t,3),decision=decision,provider=provider)
        for version,engine in [("v9",v9rules),("v10",rojak)]:
            info=engine.run_nlu(msg,cfg)
            keys=("intent","service","location")
            row[version+"_rules"]=[info[k] for k in keys]
            dialogue.refine(info,None,cfg,decision)
            row[version+"_hybrid"]=[info[k] for k in keys]
        rows.append(row)
        if len(rows)%10==0:
            print(len(rows),flush=True)
            path.with_suffix(".partial").write_text(json.dumps(rows),encoding="utf8")
    stats={g:{a:metrics([r for r in rows if g=="All" or r["industry"]==g],a) for a in ARMS} for g in ["All",*configs]}
    output=dict(audit=checks,scope="AI-authored, single turn, shared local Qwen decision per case, no customer data",
                providers=Counter(r["provider"] for r in rows),median_seconds=median(r["seconds"] for r in rows),
                metrics=stats,rows=rows)
    with path.open("x",encoding="utf8") as f:
        json.dump(output,f,ensure_ascii=False,indent=2)
    print(stats["All"],checks,output["providers"])


if __name__=="__main__":
    run(Path(sys.argv[1]))
