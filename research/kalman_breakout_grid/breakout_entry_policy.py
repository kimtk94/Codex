"""Paired breakout/retest/reversal event-policy diagnostic, training only."""
import argparse
import bisect
import json
import math
import statistics as st
from pathlib import Path
from collections import defaultdict
from baseline import load_ticks
from event_study import study
from backfill_plan import build_plan
from backfill_resume import validate_restore

MODELS=("immediate","retest","reversal")
COSTS=(.7,1.5)
HORIZONS=(60,180,300,600,900)

def decisions(ticks,i,j,side,boundary,deadline):
    """Signal at observed quote, execute strictly later observed quote."""
    result={"immediate":(i,side)}
    crossed=False
    for k in range(i,j):
        t=ticks[k]
        if t.ts>deadline:
            break
        inside=side*((t.bid+t.ask)/2-boundary)<=0
        if inside and not crossed:
            crossed=True
            if k+1<j and ticks[k+1].ts<=deadline and ticks[k+1].ts>t.ts:
                result["reversal"]=(k+1,-side)
            else:
                # Same-timestamp updates cannot establish strictly later execution.
                n=k+1
                while n<j and ticks[n].ts<=t.ts:
                    n+=1
                if n<j and ticks[n].ts<=deadline:
                    result["reversal"]=(n,-side)
        elif crossed and not inside and "retest" not in result:
            n=k+1
            while n<j and ticks[n].ts<=t.ts:
                n+=1
            if n<j and ticks[n].ts<=deadline:
                result["retest"]=(n,side)
            break
    return result

def evaluate_event(ticks,times,e):
    signal=e["signal_utc"]
    i=bisect.bisect_left(times,signal)
    # Common fixed exit from signal; entry search closes after five minutes.
    j=bisect.bisect_left(times,signal+900)
    reason=None
    if i==len(ticks) or times[i]-signal>5:
        reason="entry_gap"
    elif j==len(ticks) or times[j]-signal-900>5:
        reason="exit_gap"
    elif any(times[k+1]-times[k]>10 for k in range(i,j)):
        reason="internal_gap"
    if reason:
        return [dict(model=m,status="HOLD",reason=reason) for m in MODELS]
    d=decisions(ticks,i,j,e["side"],e["boundary"],signal+300)
    rows=[]
    for m in MODELS:
        if m not in d:
            rows.append(dict(model=m,status="NO_TRIGGER",reason=None))
            continue
        k,side=d[m]
        entry=ticks[k].ask if side==1 else ticks[k].bid
        values=[side*((t.bid if side==1 else t.ask)-entry)/entry*10000 for t in ticks[k:j+1]]
        rows.append(dict(model=m,status="OBSERVED",reason=None,side=side,
                         entry_utc=times[k],exit_utc=times[j],quote_return=values[-1],
                         mfe=max(values),mae=min(values)))
    return rows

def archive(root):
    root=Path(root)
    cov=validate_restore(root)
    if cov!=dict(reusable_uncertified=71,prior_hold=10,pending=279):
        raise ValueError("frozen coverage HOLD")
    rows,matched,seen=[],[],set()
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
        ticks=list(load_ticks(p))
        times=[t.ts for t in ticks]
        for e in study(ticks,horizons=HORIZONS)["events"]:
            key=dict(symbol=s,hour=h,signal=e["signal_utc"])
            rows.extend(dict(**key,**v) for v in evaluate_event(ticks,times,e))
            if all(e["labels"].get(str(n),{}).get("status")=="OBSERVED" for n in HORIZONS):
                matched.extend(dict(**key,horizon=n,quote_return=e["labels"][str(n)]["quote_return_bps"]) for n in HORIZONS)
    if len(seen)!=71 or len(rows)!=405:
        raise ValueError("frozen event coverage HOLD")
    groups=defaultdict(list)
    for r in rows:
        groups[r["symbol"],r["model"]].append(r)
    summary=[]
    for (s,m),v in sorted(groups.items()):
        observed=[r for r in v if r["status"]=="OBSERVED"]
        no_trigger=sum(r["status"]=="NO_TRIGGER" for r in v)
        hold=sum(r["status"]=="HOLD" for r in v)
        for c in COSTS:
            net=[r["quote_return"]-c for r in observed]
            summary.append(dict(symbol=s,model=m,cost=c,signals=len(v),observed=len(net),
                hold=hold,no_trigger=no_trigger,eligible=len(net)+no_trigger,
                wins=sum(x>0 for x in net),mean_trade=st.mean(net) if net else None,
                mean_eligible=math.fsum(net)/(len(net)+no_trigger) if len(net)+no_trigger else None))
    common=[]
    for s in sorted({r["symbol"] for r in matched}):
        for h in HORIZONS:
            v=[r["quote_return"] for r in matched if r["symbol"]==s and r["horizon"]==h]
            common.append(dict(symbol=s,horizon=h,n=len(v),mean_net_low=st.mean(v)-.7))
    return dict(status="EXPLORATORY_ONLY",coverage=cov,rows=rows,summary=summary,matched_horizons=common,
      note="Same signal and common 15-minute exit; retest recross or failed-breakout reversal confirmed on midquote, executed on strictly later quote within five minutes. Gap HOLD distinct from NO_TRIGGER; no-trigger contributes zero only to opportunity mean. Common-horizon subset selected ex post for descriptive coverage, not a trading filter. No grid fills, no OOS or strategy selection.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("training")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("ENTRY_POLICY "+json.dumps({k:v[k] for k in ("summary","matched_horizons")},allow_nan=False))
