"""Local-level Kalman innovation calibration, training-only chronological diagnostic."""
import argparse
import json
import math
from pathlib import Path
from baseline import load_ticks
from backfill_plan import build_plan
from backfill_resume import validate_restore

BASELINE=(1.,4.)
VALUES=(.001,.01,.1,1.,4.,10.,100.,1000.)
CANDIDATES=tuple((q,r) for q in VALUES for r in VALUES)
CUTOFF="2024-03-01"
BURN=20

def closes(ticks):
    bars={}
    prev=None
    for t in ticks:
        if not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask)) or not 0<t.bid<=t.ask or (prev is not None and t.ts<prev):
            raise ValueError("invalid quote")
        prev=t.ts
        bars[int(t.ts//60)]=(t.bid+t.ask)/2
    keys=sorted(bars)
    if len(keys)!=60 or keys!=list(range(keys[0],keys[0]+60)):
        raise ValueError("full contiguous hour required")
    first=bars[keys[0]]
    return [(bars[k]/first-1)*10000 for k in keys]

def score(z,q,r):
    if not all(math.isfinite(v) and v>0 for v in (q,r)) or len(z)<=BURN or not all(math.isfinite(v) for v in z):
        raise ValueError("invalid calibration inputs")
    x,p=z[0],1.
    nll,sq,norm,sign,n=0.,0.,0.,0,0
    for i,v in enumerate(z[1:],1):
        prior=p+q
        e=v-x
        var=prior+r
        # Score before observing current close; burn-in never scored.
        if i>=BURN:
            nll+=.5*(math.log(2*math.pi*var)+e*e/var)
            sq+=e*e
            norm+=e*e/var
            n+=1
        k=prior/var
        x+=k*e
        p=(1-k)*prior
    return dict(n=n,nll=nll,sq=sq,nis=norm)

def metrics(blocks,q,r):
    v=[score(z,q,r) for z in blocks]
    n=sum(a["n"] for a in v)
    if not n:
        raise ValueError("empty partition")
    return dict(hours=len(v),n=n,mean_nll=math.fsum(a["nll"] for a in v)/n,
                rmse=math.sqrt(math.fsum(a["sq"] for a in v)/n),
                mean_nis=math.fsum(a["nis"] for a in v)/n)

def fit(early):
    ranked=[(metrics(early,q,r)["mean_nll"],q,r) for q,r in CANDIDATES]
    _,q,r=min(ranked)
    return q,r

def compare(early,late):
    q,r=fit(early)
    return dict(q=q,r=r,grid_edge=q in (VALUES[0],VALUES[-1]) or r in (VALUES[0],VALUES[-1]),
                early_fixed=metrics(early,*BASELINE),early_fitted=metrics(early,q,r),
                late_fixed=metrics(late,*BASELINE),late_fitted=metrics(late,q,r))

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    if coverage!=dict(reusable_uncertified=71,prior_hold=10,pending=279):
        raise ValueError("frozen coverage HOLD")
    groups={}
    seen=set()
    for row in build_plan()["rows"]:
        if row["split"]!="train":
            continue
        s,h=row["symbol"],row["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        if (s,h) in seen:
            raise ValueError("duplicate hour")
        seen.add((s,h))
        groups.setdefault(s,{"early":[],"late":[]})["early" if h[:10]<CUTOFF else "late"].append(closes(load_ticks(p)))
    if len(seen)!=71 or set(groups)!={"XAUUSD","EURUSD","USDJPY","BTCUSD","ETHUSD"}:
        raise ValueError("coverage HOLD")
    result={s:compare(v["early"],v["late"]) for s,v in sorted(groups.items())}
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,cutoff=CUTOFF,
                candidate_count=len(CANDIDATES),burn=BURN,baseline=list(BASELINE),symbols=result,
                note="Independent contiguous hour resets with fixed P0=1; one-step innovation Gaussian NLL, not trading PnL. Early-only selection; late training dates already inspected, NOT independent OOS. Local-level model, no rolling-window parity or strategy changes.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("KALMAN_COVARIANCE "+json.dumps(v,allow_nan=False))
