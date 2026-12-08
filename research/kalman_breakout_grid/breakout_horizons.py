"""Training-only nonoverlapping breakout event horizon diagnostics."""
import argparse
import json
import statistics as st
from pathlib import Path
from collections import defaultdict
from baseline import load_ticks
from backfill_plan import build_plan
from backfill_resume import validate_restore
from event_study import study
from regime_features import prior_features
from regime_audit import classify

HORIZONS=(60,180,300,600,900)
COSTS=(.7,1.5)

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        for partition in ("all", "early" if r["hour"][:10]<"2024-03-01" else "late"):
            for regime in ("all",r["regime"]):
                groups[r["symbol"],partition,regime,r["horizon"]].append(r)
    out=[]
    for (s,p,g,h),v in sorted(groups.items()):
        valid=[r for r in v if r["status"]=="OBSERVED"]
        for cost in COSTS:
            net=[r["quote_return_bps"]-cost for r in valid]
            out.append(dict(symbol=s,partition=p,regime=g,horizon=h,cost=cost,
                signals=len(v),observed=len(valid),hold=len(v)-len(valid),
                dates=len({r["hour"][:10] for r in valid}),wins=sum(x>0 for x in net),
                mean_net=st.mean(net) if net else None,
                median_net=st.median(net) if net else None,
                revert_rate=st.mean(r["reverted"] for r in valid) if valid else None,
                median_mfe=st.median(r["mfe_bps"]-cost for r in valid) if valid else None,
                median_mae=st.median(r["mae_bps"]-cost for r in valid) if valid else None))
    return out

def evaluate(ticks,s,h):
    ticks=list(ticks)
    f=prior_features(ticks)
    v=study(ticks,horizons=HORIZONS)
    rows=[]
    for e in v["events"]:
        feat=f.get(int(e["signal_utc"]//60))
        regime=classify(feat)[0] if feat is not None else "HOLD_WARMUP"
        for n in HORIZONS:
            label=e["labels"].get(str(n),dict(status="HOLD",reason=e.get("entry_hold_reason","missing")))
            if label["status"]=="OBSERVED" and not label["mae_bps"]<=label["quote_return_bps"]<=label["mfe_bps"]:
                raise ValueError("excursion accounting HOLD")
            rows.append(dict(symbol=s,hour=h,signal=e["signal_utc"],side=e["side"],regime=regime,horizon=n,**label))
    if len(rows)!=len(v["events"])*len(HORIZONS):
        raise ValueError("horizon coverage HOLD")
    return rows

def archive(root):
    root=Path(root)
    cov=validate_restore(root)
    if cov!=dict(reusable_uncertified=71,prior_hold=10,pending=279):
        raise ValueError("frozen coverage HOLD")
    rows,seen=[],set()
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        if (s,h) in seen:
            raise ValueError("duplicate hour")
        seen.add((s,h))
        rows.extend(evaluate(load_ticks(p),s,h))
    if len(seen)!=71:
        raise ValueError("coverage HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=cov,rows=rows,summary=summarize(rows),
        note="Completed-minute breakout events, 15-minute signal embargo, independent hours; not grid fills. Entry delay can cause slight overlap of realized windows. Bid/ask already included; extra costs assumed. Reversion to prior breakout boundary is descriptive not a trade signal. Missing outcomes HOLD; late dates already inspected, not OOS.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("training")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("BREAKOUT_HORIZONS "+json.dumps([r for r in v["summary"] if r["regime"]=="all" and r["partition"]=="all"],allow_nan=False))
