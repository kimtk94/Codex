"""Within-hour redundancy audit and fixed exploratory regime labels. No fitting."""
import argparse
import itertools
import json
import math
import statistics as st
from collections import Counter
from pathlib import Path
from baseline import load_ticks
from backfill_plan import build_plan
from backfill_resume import validate_restore
from regime_features import NAMES, prior_features
from warmup_sensitivity import fixture

# Fixed hypotheses, not thresholds learned from the pilot.
MIN_PAIRS=20
REDUNDANT_RHO=.95

def ranks(values):
    result=[0.]*len(values)
    ordered=sorted(range(len(values)),key=values.__getitem__)
    i=0
    while i<len(ordered):
        j=i+1
        while j<len(ordered) and values[ordered[j]]==values[ordered[i]]:
            j+=1
        for k in ordered[i:j]:
            result[k]=(i+j+1)/2
        i=j
    return result

def rho(pairs):
    if len(pairs)<MIN_PAIRS:
        return None
    a,b=map(ranks,zip(*pairs))
    if len(set(a))<2 or len(set(b))<2:
        return None
    return st.correlation(a,b)

def classify(f):
    er,chop,slope,rv=f["er20"],f["chop14"],f["kalman_slope_bps"],f["rv_ratio20_60"]
    if er is None or chop is None or slope is None:
        trend="HOLD_UNDEFINED"
    elif er>=.6 and chop<=38.2:
        trend="TREND_UP" if slope>0 else "TREND_DOWN" if slope<0 else "MIXED"
    elif er<=.3 and chop>=55:
        trend="RANGE"
    else:
        trend="MIXED"
    vol="HOLD_UNDEFINED" if rv is None else "EXPANSION" if rv>=1.25 else "CONTRACTION" if rv<=.8 else "NORMAL"
    return trend,vol

def audit(rows):
    seq=list(rows.values())
    coverage={}
    for k in NAMES:
        v=[f[k] for f in seq if f[k] is not None]
        if any(not math.isfinite(x) for x in v):
            raise ValueError("nonfinite feature")
        coverage[k]=dict(n=len(v),missing=len(seq)-len(v),
            status="UNAVAILABLE" if not v else "CONSTANT" if max(v)-min(v)<=1e-10 else "VARIABLE")
    correlations=[]
    for a,b in itertools.combinations(NAMES,2):
        pairs=[(f[a],f[b]) for f in seq if f[a] is not None and f[b] is not None]
        v=rho(pairs) if coverage[a]["status"]=="VARIABLE" and coverage[b]["status"]=="VARIABLE" else None
        correlations.append(dict(a=a,b=b,n=len(pairs),rho=v,
            status="HOLD" if v is None else "REDUNDANCY_CANDIDATE" if abs(v)>=REDUNDANT_RHO else "DESCRIPTIVE"))
    trend,vol=Counter(),Counter()
    for f in seq:
        t,v=classify(f)
        trend[t]+=1
        vol[v]+=1
    return dict(minutes=len(seq),coverage=coverage,pairs=correlations,trend=dict(trend),volatility=dict(vol))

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
            rows.append(dict(symbol=s,hour_utc=h,**audit(prior_features(load_ticks(p)))))
    if len(rows)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    by_pair=[]
    for a,b in itertools.combinations(NAMES,2):
        vals=[p["rho"] for row in rows for p in row["pairs"] if p["a"]==a and p["b"]==b and p["rho"] is not None]
        by_pair.append(dict(a=a,b=b,eligible_hours=len(vals),median_rho=st.median(vals) if vals else None,
            high_abs_hours=sum(abs(v)>=REDUNDANT_RHO for v in vals)))
    dates=sorted({r["hour_utc"][:10] for r in rows})
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,dates=dates,rows=rows,by_pair=by_pair,
        policy="Within-hour Spearman only, descriptive; overlapping minutes not independent. Fixed candidate labels, no fitting, no p-values, no feature selection, no trading. Fixed covariance is not empirical uncertainty.")

def synthetic():
    out={}
    for kind in ("flat","reversal","oscillation"):
        parts,_=fixture(kind)
        out[kind]=audit(prior_features([t for p in parts for t in p]))
    return dict(status="SYNTHETIC_ONLY",cases=out)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--training",type=Path)
    a=p.parse_args()
    result=archive(a.training) if a.training else synthetic()
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    if a.training:
        print("REGIME_AUDIT "+json.dumps(dict(status=result["status"],dates=result["dates"],hours=len(result["rows"]),minutes=sum(r["minutes"] for r in result["rows"]),pairs=result["by_pair"],labels=[dict(symbol=r["symbol"],hour_utc=r["hour_utc"],trend=r["trend"],volatility=r["volatility"]) for r in result["rows"]]),allow_nan=False))
