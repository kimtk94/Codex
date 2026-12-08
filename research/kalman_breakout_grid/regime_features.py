"""Causal descriptive regime features; no fitted thresholds or trading."""
import argparse
import json
import math
import statistics as st
from pathlib import Path
from baseline import load_ticks
from backfill_plan import build_plan
from backfill_resume import validate_restore
from warmup_sensitivity import fixture

NAMES=("er20","chop14","bbw20","rv20_bps","rv60_bps","rv_ratio20_60","hurst_rms120","kalman_slope_bps","kalman_innovation_bps","kalman_posterior_var_bp2")
def hurst_rms(closes):
    """Exploratory RMS log-price increment scaling, not a certified H estimator."""
    if len(closes)<120:
        return None
    z=[math.log(x) for x in closes[-120:]]
    lags=(1,2,4,8,16)
    y=[]
    for lag in lags:
        ms=st.mean((b-a)**2 for a,b in zip(z,z[lag:]))
        if ms<=0:
            return None
        y.append(.5*math.log(ms))
    x=[math.log(k) for k in lags]
    xm,ym=st.mean(x),st.mean(y)
    return sum((a-xm)*(b-ym) for a,b in zip(x,y))/sum((a-xm)**2 for a in x)

def features(bars):
    """Completed, contiguous OHLC midquote bars only."""
    if len(bars)<21:
        return None
    closes=[b[3] for b in bars]
    logret=[math.log(b/a)*10000 for a,b in zip(closes,closes[1:])]
    path=sum(abs(b-a) for a,b in zip(closes[-21:],closes[-20:]))
    tr=[max(b[1]-b[2],abs(b[1]-a[3]),abs(b[2]-a[3])) for a,b in zip(bars[-15:],bars[-14:])]
    span=max(b[1] for b in bars[-14:])-min(b[2] for b in bars[-14:])
    rv20=math.sqrt(st.mean(x*x for x in logret[-20:]))
    rv60=math.sqrt(st.mean(x*x for x in logret[-60:])) if len(logret)>=60 else None
    # Fixed local-level model in bp relative to first close of latest 60 bars.
    window=closes[-60:]
    z=[(v/window[0]-1)*10000 for v in window]
    x,p=0.,1.
    for v in z[1:]:
        prev=x
        prior=p+1.
        innovation=v-x
        k=prior/(prior+4.)
        x+=k*innovation
        p=(1-k)*prior
    return dict(er20=abs(closes[-1]-closes[-21])/path if path else 0.,
        chop14=100*math.log10(sum(tr)/span)/math.log10(14) if span>0 and sum(tr)>0 else None,
        bbw20=4*st.pstdev(closes[-20:])/st.mean(closes[-20:]),
        rv20_bps=rv20,rv60_bps=rv60,rv_ratio20_60=rv20/rv60 if rv60 else None,
        hurst_rms120=hurst_rms(closes),
        kalman_slope_bps=x-prev,kalman_innovation_bps=innovation,kalman_posterior_var_bp2=p)

def prior_features(ticks):
    bars={}
    prev=None
    for t in ticks:
        if (not all(math.isfinite(v) for v in (t.ts,t.bid,t.ask))
            or not 0<t.bid<=t.ask or (prev is not None and t.ts<prev)):
            raise ValueError("invalid tick stream")
        prev=t.ts
        m=int(t.ts//60)
        v=(t.bid+t.ask)/2
        if m not in bars:
            bars[m]=[v,v,v,v]
        else:
            b=bars[m]
            b[1],b[2],b[3]=max(b[1],v),min(b[2],v),v
    out,history={},[]
    for m in sorted(bars):
        if m-1 not in bars:
            history=[]
        f=features(history)
        if f is not None:
            out[m]=f
        history.append(bars[m])
        history=history[-120:]
    return out

def summarize(rows):
    return {k:dict(n=len(v),median=st.median(v) if v else None)
            for k in NAMES for v in [[f[k] for f in rows.values() if f[k] is not None]]}

def synthetic():
    out={}
    for kind in ("flat","reversal","oscillation"):
        parts,_=fixture(kind)
        f=prior_features([t for part in parts for t in part])
        out[kind]=summarize(f)
    return dict(status="SYNTHETIC_ONLY",cases=out)

def archive(root):
    root=Path(root)
    counts=validate_restore(root)
    rows=[]
    for row in build_plan()["rows"]:
        if row["split"]!="train":
            continue
        s,h=row["symbol"],row["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if p.exists():
            f=prior_features(load_ticks(p))
            rows.append(dict(symbol=s,hour_utc=h,features=summarize(f)))
    if len(rows)!=counts["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    return dict(status="EXPLORATORY_ONLY",coverage=counts,rows=rows,
        note="Isolated hours, no inferred continuity, no outcome labels. RMS scaling is exploratory; fixed Q/R covariance is model-assumed, not learned uncertainty. RV is RMS per minute, not annualized.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--training",type=Path)
    a=p.parse_args()
    result=archive(a.training) if a.training else synthetic()
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("REGIME_FEATURES "+json.dumps(result,allow_nan=False))
