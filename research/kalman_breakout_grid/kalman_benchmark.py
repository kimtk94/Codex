"""Chronological Kalman forecast and direction benchmark, research only."""
import argparse
import json
import math
from collections import Counter
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks
from adaptive_pilot import prior_atr, COST_PROFILES
from grid_spacing import spacing
from basket_attribution import check_basket
from kalman_covariance import BASELINE, CUTOFF, BURN, closes, fit, metrics
from backfill_plan import build_plan
from backfill_resume import validate_restore

MODELS=("both","fixed","fitted","last_return")
def sign(x):
    return int(x>0)-int(x<0)

def predictions(z,q,r):
    if not all(math.isfinite(x) and x>0 for x in (q,r)) or not z or not all(math.isfinite(x) for x in z):
        raise ValueError("invalid covariance or closes")
    x,p=z[0],1.
    out={}
    for i,v in enumerate(z[1:],1):
        prev=x
        prior=p+q
        k=prior/(prior+r)
        x+=k*(v-x)
        p=(1-k)*prior
        # For minute i+1 only, after minute i has completed.
        out[i+1]=(x,sign(x-prev))
    return out

def random_walk(blocks):
    err=[b[i]-b[i-1] for b in blocks for i in range(BURN,len(b))]
    if not err:
        raise ValueError("empty partition")
    return dict(n=len(err),rmse=math.sqrt(math.fsum(e*e for e in err)/len(err)),
                mae=math.fsum(abs(e) for e in err)/len(err))

def replay(ticks,qr):
    ticks=list(ticks)
    z=closes(ticks)
    start=int(ticks[0].ts//60)
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    atr=prior_atr(norm)
    fixed=predictions(z,*BASELINE)
    fitted=predictions(z,*qr)
    rows=[]
    for fee,slip in COST_PROFILES:
        for model in MODELS:
            cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
            def step_at(t):
                m=int(t.ts//60)
                return spacing("legacy",atr[m],t.ask-t.bid) if m-start>=21 and m in atr else None
            def side_at(t):
                i=int(t.ts//60)-start
                if i<21:
                    return 0
                if model=="last_return":
                    return sign(z[i-1]-z[i-2])
                return (fixed if model=="fixed" else fitted)[i][1]
            trace=[]
            v=simulate(norm,cfg,step_at=step_at,trace=trace.append,
                       direction_at=None if model=="both" else side_at)
            b=[check_basket(x) for x in trace]
            if len(b)!=v["placements"] or sum(len(x["legs"]) for x in b)!=v["fills"]:
                raise ValueError("fill accounting HOLD")
            if not math.isclose(math.fsum(x["pnl"] for x in b),v["net_pnl"],abs_tol=1e-8):
                raise ValueError("PnL reconciliation HOLD")
            if model!="both" and any(l["side"]!=side_at(Tick(x["start"],1.,1.)) for x in b for l in x["legs"]):
                raise ValueError("direction mismatch HOLD")
            traded=[x for x in b if x["legs"]]
            sums={k:math.fsum(x[k] for x in traded) for k in ("gross_mid","spread","fee","slippage")}
            if not math.isclose(sums["gross_mid"]-sums["spread"]-sums["fee"]-sums["slippage"],v["net_pnl"],abs_tol=1e-8):
                raise ValueError("cost reconciliation HOLD")
            sums["fee_cost"]=sums.pop("fee")
            rows.append(dict(model=model,fee=fee,slip=slip,pnl=v["net_pnl"],
                fills=v["fills"],placements=v["placements"],filled_baskets=len(traded),
                close_reasons=dict(Counter(x["reason"] for x in traded)),**sums))
    return rows

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    if coverage!=dict(reusable_uncertified=71,prior_hold=10,pending=279):
        raise ValueError("frozen coverage HOLD")
    early,late={},{}
    seen=set()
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
        if h[:10]<CUTOFF:
            early.setdefault(s,[]).append(closes(ticks))
        else:
            late.setdefault(s,[]).append((h,ticks))
    if len(seen)!=71 or sum(map(len,late.values()))!=21 or set(early)!=set(late) or len(early)!=5:
        raise ValueError("partition HOLD")
    forecasts,rows,summary={},{},[]
    for s in sorted(early):
        qr=fit(early[s])
        blocks=[closes(t) for h,t in late[s]]
        forecasts[s]=dict(q=qr[0],r=qr[1],fixed=metrics(blocks,*BASELINE),
                          fitted=metrics(blocks,*qr),random_walk=random_walk(blocks))
        rows[s]=[dict(hour=h,scenarios=replay(t,qr)) for h,t in late[s]]
        for fee,slip in COST_PROFILES:
            for m in MODELS:
                v=[a for h in rows[s] for a in h["scenarios"] if (a["model"],a["fee"],a["slip"])==(m,fee,slip)]
                if len(v)!=len(blocks):
                    raise ValueError("paired coverage HOLD")
                sums={k:math.fsum(x[k] for x in v) for k in ("pnl","gross_mid","spread","fee_cost","slippage")}
                summary.append(dict(symbol=s,model=m,execution_fee=fee,execution_slip=slip,
                    hours=len(v),fills=sum(x["fills"] for x in v),placements=sum(x["placements"] for x in v),
                    traded_hours=sum(x["fills"]>0 for x in v),**sums))
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,cutoff=CUTOFF,forecast=forecasts,
                rows=rows,summary=summary,
                note="Random walk forecasts the last close and has no directional signal. last_return is a separate momentum heuristic, not random walk. All forecasts use the same 40 scored closes per hour; trades start at minute 21. Q/R fit on early dates only; later dates already inspected, NOT independent OOS. No strategy selection or deployment.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("KALMAN_BENCHMARK "+json.dumps({k:v[k] for k in ("status","coverage","forecast","summary")},allow_nan=False))
