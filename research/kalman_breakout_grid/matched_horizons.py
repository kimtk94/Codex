"""Matched placement-time quote-touch study, training only; no simulated PnL."""
import argparse
import json
import math
from bisect import bisect_left
from collections import defaultdict, Counter
from pathlib import Path
from baseline import Tick, load_ticks
from adaptive_pilot import prior_atr
from regime_features import prior_features
from grid_spacing import spacing
from backfill_plan import build_plan
from backfill_resume import validate_restore
from warmup_readiness import timestamp

HORIZONS=(5,10,15,30)
ANCHORS=(21,25,29)
SPACING=("legacy","spread8")
MAX_GAP=120

def observe(ticks, times, index, step, side):
    if not 0<=index<len(ticks) or not math.isfinite(step) or step<=0 or side not in (-1,0,1):
        raise ValueError("invalid anchor")
    t=ticks[index]
    mid=(t.bid+t.ask)/2
    if not mid-step<t.bid<=t.ask<mid+step:
        raise ValueError("invalid trigger levels")
    end=bisect_left(times,t.ts+60*max(HORIZONS),lo=index+1)
    if end==len(ticks) or any(not 0<=b-a<=MAX_GAP for a,b in zip(times[index:end],times[index+1:end+1])):
        return dict(status="HOLD_COVERAGE",rows=[])
    rows=[]
    for h in HORIZONS:
        stop=bisect_left(times,t.ts+60*h,lo=index+1)
        window=ticks[index+1:stop]
        up=next((q.ts-t.ts for q in window if q.ask>=mid+step),None)
        down=next((q.ts-t.ts for q in window if q.bid<=mid-step),None)
        outcome="BOTH" if up is not None and down is not None else "UP" if up is not None else "DOWN" if down is not None else "NEITHER"
        chosen=up if side==1 else down if side==-1 else None
        other=down if side==1 else up if side==-1 else None
        directional="ABSTAIN" if side==0 else "BOTH" if chosen is not None and other is not None else "SELECTED_ONLY" if chosen is not None else "OPPOSITE_ONLY" if other is not None else "NEITHER"
        rows.append(dict(horizon=h,outcome=outcome,directional=directional,up_seconds=up,down_seconds=down))
    return dict(status="OBSERVED",rows=rows)

def evaluate(ticks,hour):
    ticks=list(ticks)
    if not ticks:
        raise ValueError("empty quotes")
    lo=timestamp(hour)
    if any(not lo<=t.ts<lo+3600 for t in ticks):
        raise ValueError("hour boundary HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    times=[t.ts for t in norm]
    feats,atr=prior_features(norm),prior_atr(norm)
    rows=[]
    for minute in ANCHORS:
        idx=bisect_left(times,lo+60*minute)
        key=int((lo+60*minute)//60)
        for space in SPACING:
            anchor=dict(minute=minute,spacing=space)
            if idx==len(norm) or int(norm[idx].ts//60)!=key or key not in feats or key not in atr:
                rows.append(dict(anchor,status="HOLD_WARMUP",rows=[]))
                continue
            t=norm[idx]
            slope=feats[key]["kalman_slope_bps"]
            side=1 if slope>0 else -1 if slope<0 else 0
            step=spacing(space,atr[key],t.ask-t.bid)
            rows.append(dict(anchor,side=side,step=step,spread=t.ask-t.bid,anchor_ts=t.ts,
                             **observe(norm,times,idx,step,side)))
    return rows

def summary(rows):
    groups=defaultdict(list)
    for row in rows:
        for a in row["anchors"]:
            groups[("ALL",a["spacing"])].append(a)
            groups[(row["symbol"],a["spacing"])].append(a)
    out=[]
    for (symbol,space),anchors in sorted(groups.items()):
        for h in HORIZONS:
            observed=[x for a in anchors for x in a["rows"] if x["horizon"]==h]
            outcomes=Counter(x["outcome"] for x in observed)
            dirs=Counter(x["directional"] for x in observed)
            out.append(dict(symbol=symbol,spacing=space,horizon=h,planned=len(anchors),observed=len(observed),
                held=len(anchors)-len(observed),outcomes=dict(outcomes),directional=dict(dirs)))
    return out

def run(root):
    root=Path(root)
    cov=validate_restore(root)
    if cov!={"reusable_uncertified":13,"prior_hold":7,"pending":340}:
        raise ValueError("frozen coverage HOLD")
    rows=[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if p.exists():
            rows.append(dict(symbol=s,hour_utc=h,anchors=evaluate(load_ticks(p),h)))
    if len(rows)!=13:
        raise ValueError("hour count HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=cov,rows=rows,summary=summary(rows),
        note="Fixed minute 21/25/29 anchors; all four horizons share complete 30-minute observation eligibility. First observed quote touch, not fill or PnL. Overlapping anchors are not independent. Short isolated-hour warmup; no validation/OOS or optimization.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=run(a.root)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("MATCHED_HORIZONS "+json.dumps(v["summary"],allow_nan=False))
