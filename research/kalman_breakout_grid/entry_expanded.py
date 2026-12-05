"""Expanded frozen event-policy diagnostic; no fitting or selection."""
import argparse
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path
from baseline import load_ticks
from event_study import study
from breakout_entry_policy import evaluate_event, HORIZONS, MODELS, COSTS
from backfill_plan import build_plan
from backfill_resume import validate_restore
from regime_features import prior_features as regime_features
from regime_audit import classify
from indicator_gate import prior_features as indicator_features

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        for partition in ("all",r["partition"]):
            groups[r["symbol"],partition,r["model"]].append(r)
    out=[]
    for (s,p,m),v in sorted(groups.items()):
        a=[r for r in v if r["status"]=="OBSERVED"]
        no=sum(r["status"]=="NO_TRIGGER" for r in v)
        for c in COSTS:
            net=[r["quote_return"]-c for r in a]
            out.append(dict(symbol=s,partition=p,model=m,cost=c,signals=len(v),
                observed=len(a),no_trigger=no,hold=len(v)-len(a)-no,
                wins=sum(x>0 for x in net),mean_trade=st.mean(net) if net else None,
                mean_eligible=math.fsum(net)/(len(a)+no) if len(a)+no else None))
    return out

def feature_summary(rows):
    groups=defaultdict(list)
    for r in rows:
        if r["status"]=="OBSERVED":
            outcome="WIN" if r["quote_return"]>.7 else "LOSS_OR_FLAT"
            groups[r["symbol"],r["model"],outcome].append(r)
    out=[]
    for (s,m,o),v in sorted(groups.items()):
        fields={}
        for k in ("er20","chop14","kalman_slope_bps","macd","hist","rsi","adx"):
            vals=[r["features"][k] for r in v if r["features"].get(k) is not None]
            fields[k]=dict(n=len(vals),median=st.median(vals) if vals else None)
        out.append(dict(symbol=s,model=m,outcome=o,n=len(v),features=fields))
    return out

def archive(root,reference):
    root=Path(root)
    cov=validate_restore(root)
    if cov!=dict(reusable_uncertified=80,prior_hold=10,pending=270):
        raise ValueError("frozen coverage HOLD")
    ref=json.loads(Path(reference).read_text())
    if ref["coverage"]!=dict(reusable_uncertified=71,prior_hold=10,pending=279) or len(ref["rows"])!=405:
        raise ValueError("reference coverage HOLD")
    def key(r): return (r["symbol"],r["hour"],r["signal"],r["model"])
    expected={key(r):r for r in ref["rows"]}
    if len(expected)!=405:
        raise ValueError("duplicate reference")
    seen,matched,rows=set(),set(),[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists(): continue
        if (s,h) in seen: raise ValueError("duplicate hour")
        seen.add((s,h))
        ticks=list(load_ticks(p))
        times=[t.ts for t in ticks]
        reg=regime_features(ticks)
        ind=indicator_features(ticks)
        for e in study(ticks,horizons=HORIZONS)["events"]:
            minute=int(e["signal_utc"]//60)
            a=reg.get(minute,{})
            b=ind.get(minute,{})
            features={**a,**b}
            if any(x is not None and not math.isfinite(x) for x in features.values()):
                raise ValueError("nonfinite feature HOLD")
            for v in evaluate_event(ticks,times,e):
                row=dict(symbol=s,hour=h,signal=e["signal_utc"],**v)
                k=key(row)
                if k in expected:
                    if row!=expected[k]: raise ValueError("reference replay mismatch HOLD")
                    matched.add(k)
                rows.append(dict(row,partition="previous" if k in expected else "added",
                                 regime=classify(a)[0] if a else "HOLD_WARMUP",features=features))
    if len(seen)!=80 or matched!=set(expected) or len({key(r) for r in rows})!=len(rows):
        raise ValueError("coverage or replay HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=cov,reference_matches=len(matched),
                rows=rows,summary=summarize(rows),feature_summary=feature_summary(rows),
                note="Added event identities are newly acquired training data, not independent OOS. Features at original signal only; indicators unavailable before 34 completed bars. No imputation, no fitted thresholds, no selection. Outcome groups descriptive, not predictors; native-price MACD compared within symbol only.")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training")
    p.add_argument("reference")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training,a.reference)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("ENTRY_EXPANDED "+json.dumps(dict(coverage=v["coverage"],reference_matches=v["reference_matches"],summary=v["summary"],feature_summary=[r for r in v["feature_summary"] if (r["symbol"],r["model"]) in (("EURUSD","retest"),("XAUUSD","reversal"))]),allow_nan=False))
