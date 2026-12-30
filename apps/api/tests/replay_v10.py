"""Replay a saved challenge after diagnosis. Scores from this script are development-only."""
import csv
import hashlib
import json
import sys
from pathlib import Path
from runtime import dialogue,rojak
from tests.evaluate_industries import EXAMPLES,config
from tests.evaluate_v10 import metrics,SOURCE,ARMS


def replay(report,dest):
    data=json.loads(report.read_text(encoding="utf8"))
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest()==data["audit"]["sha256"]
    rows=data["rows"]
    assert len(rows)==80
    cfgs={e["industry"]:config(e) for e in EXAMPLES}
    for row,original in zip(rows,json.loads(SOURCE.read_text(encoding="utf8")),strict=True):
        cfg=cfgs[row["industry"]]
        assert row["message"]==original["message"] and row["industry"]==original["industry"]
        assert row["expected"]==[original[k] for k in ("intent","service","area")]
        info=rojak.run_nlu(row["message"],cfg)
        dialogue.refine(info,None,cfg,row["decision"])
        row["replay"]=[info[k] for k in ("intent","service","location")]
    for arm in ARMS:
        assert metrics(rows,arm)==data["metrics"]["All"][arm]
    results=metrics(rows,"replay")
    def changes(first,last):
        return {k:sum((r[first]==r["expected"],r[last]==r["expected"])==v for r in rows)
                for k,v in {"gains":(False,True),"losses":(True,False),"both":(True,True),"neither":(False,False)}.items()}
    summary=dict(scope="Post-review replay using saved model suggestions. Not fresh evaluation.",
        replay=results,version_change=changes("v9_hybrid","v10_hybrid"),
        model_change=changes("v10_rules","v10_hybrid"),post_review=changes("v10_hybrid","replay"))
    with dest.with_suffix(".csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f)
        keys=["expected",*ARMS,"replay"]
        w.writerow(["Case","Industry","Customer message",*(k+" "+field for k in keys for field in ["intent","service","area"]),"V10 exact","Replay exact"])
        for i,r in enumerate(rows,1):
            msg=r["message"]
            if msg.startswith(("=","+","-","@")):
                msg="'"+msg
            w.writerow([i,r["industry"],msg,*(v for k in keys for v in r[k]),r["expected"]==r["v10_hybrid"],r["expected"]==r["replay"]])
    dest.with_suffix(".json").write_text(json.dumps(summary,indent=2),encoding="utf8")
    print(summary)


if __name__=="__main__":
    replay(*map(Path,sys.argv[1:]))
