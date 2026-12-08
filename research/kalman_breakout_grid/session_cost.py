"""Duration-weighted quote cost diagnostics with matched UTC minute coverage."""
import argparse
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path
from baseline import Tick,load_ticks
from adaptive_pilot import prior_atr
from regime_features import prior_features
from cost_gate import DESIGN_FEE,DESIGN_SLIP
from backfill_plan import build_plan
from backfill_resume import validate_restore

MAX_GAP=10.
MIN_SECONDS=48.
UNIVERSE=("XAUUSD","EURUSD","USDJPY","BTCUSD","ETHUSD")

def duration_metrics(ticks, atr, eligible):
    ticks=list(ticks)
    out=defaultdict(lambda:[0.,0.,0.,0.])
    for t in ticks:
        if not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask)) or not 0<t.bid<=t.ask:
            raise ValueError("invalid quote")
    for t,nxt in zip(ticks,ticks[1:]):
        gap=nxt.ts-t.ts
        if gap<0:
            raise ValueError("unordered quote")
        if gap>MAX_GAP or gap==0:
            continue
        pos=t.ts
        while pos<nxt.ts:
            minute=int(pos//60)
            end=min(nxt.ts,(minute+1)*60)
            dur=end-pos
            if minute in eligible and minute in atr:
                spread=t.ask-t.bid
                cost=spread+2*(DESIGN_FEE+DESIGN_SLIP)
                ratio=atr[minute]/cost
                v=out[minute]
                v[0]+=dur
                v[1]+=dur*spread
                v[2]+=dur*(ratio>=1)
                v[3]+=dur*(ratio>=2)
            pos=end
    rows=[]
    for m in sorted(eligible):
        secs,spread,ge1,ge2=out[m]
        if secs>60+1e-7:
            raise ValueError("overlapping duration")
        rows.append(dict(minute=m,seconds=secs,status="OBSERVED" if secs>=MIN_SECONDS else "HOLD_COVERAGE",
                         mean_spread=spread/secs if secs>=MIN_SECONDS else None,
                         share_ge1=ge1/secs if secs>=MIN_SECONDS else None,
                         share_ge2=ge2/secs if secs>=MIN_SECONDS else None))
    return rows

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks:
        raise ValueError("empty quote stream")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    atr=prior_atr(norm)
    feats=prior_features(norm)
    return duration_metrics(norm,atr,set(atr)&set(feats))

def summarize(rows):
    valid=[r for r in rows if r["status"]=="OBSERVED"]
    secs=sum(r["seconds"] for r in valid)
    return dict(minutes=len(rows),observed=len(valid),hold=len(rows)-len(valid),seconds=secs,
        mean_spread=sum(r["mean_spread"]*r["seconds"] for r in valid)/secs if secs else None,
        share_ge1=sum(r["share_ge1"]*r["seconds"] for r in valid)/secs if secs else None,
        share_ge2=sum(r["share_ge2"]*r["seconds"] for r in valid)/secs if secs else None)

def matched(hours):
    groups=defaultdict(dict)
    for h in hours:
        if h["symbol"] in groups[h["hour_utc"]]:
            raise ValueError("duplicate symbol hour")
        groups[h["hour_utc"]][h["symbol"]]=h["minutes"]
    result=[]
    for hour,group in sorted(groups.items()):
        missing=sorted(set(UNIVERSE)-set(group))
        common=set.intersection(*[{r["minute"] for r in group[s] if r["status"]=="OBSERVED"} for s in UNIVERSE]) if not missing else set()
        result.append(dict(hour_utc=hour,missing_symbols=missing,matched_minutes=len(common),
            status="EXPLORATORY_ONLY" if common else "HOLD_MATCHED_COVERAGE",
            symbols={s:summarize([r for r in group[s] if r["minute"] in common]) for s in UNIVERSE} if common else {}))
    return result

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    rows=[]
    for row in build_plan()["rows"]:
        if row["split"]!="train":
            continue
        s,h=row["symbol"],row["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if p.exists():
            minutes=evaluate(load_ticks(p))
            rows.append(dict(symbol=s,hour_utc=h,minutes=minutes,summary=summarize(minutes)))
    if len(rows)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,rows=rows,matched=matched(rows),
        note="Observed quote duration only; gaps over 10 seconds excluded, no final quote extrapolation; >=48 seconds per eligible minute. Common UTC minutes across all five instruments, no imputation. ATR and regime features are causal; duration aggregation is ex-post descriptive, not a signal. Quote duration is not trade volume. No fitted session effects or ranking.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("SESSION_COST "+json.dumps(dict(status=v["status"],matched=v["matched"],hours=[dict(symbol=r["symbol"],hour_utc=r["hour_utc"],**r["summary"]) for r in v["rows"]]),allow_nan=False))
