"""Paired first-side OCO research. No live execution or parameter selection."""
import argparse
import json
import math
from pathlib import Path
from baseline import Tick,Config,simulate,load_ticks
from adaptive_pilot import prior_atr,COST_PROFILES
from cost_gate import ratio,DESIGN_FEE,DESIGN_SLIP
from regime_features import prior_features
from basket_attribution import check_basket
from backfill_plan import build_plan
from backfill_resume import validate_restore

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats=prior_features(norm)
    atr=prior_atr(norm)
    rows=[]
    for fee,slip in COST_PROFILES:
        for threshold in (0.,2.):
            cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
            def step_at(t):
                m=int(t.ts//60)
                if m not in feats or m not in atr:
                    return None
                a=atr[m]
                spread=t.ask-t.bid
                if threshold and ratio(a,spread,DESIGN_FEE,DESIGN_SLIP)<threshold:
                    return None
                return max(.25,a,4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
            pair=[]
            for oco in (False,True):
                trace=[]
                try:
                    v=simulate(norm,cfg,step_at=step_at,trace=trace.append,oco=oco)
                except ValueError as exc:
                    if oco and str(exc)=="OCO simultaneous opposite triggers HOLD":
                        pair.append(dict(model="OCO",status="HOLD",reason=str(exc)))
                        continue
                    raise
                baskets=[check_basket(b) for b in trace]
                if len(baskets)!=v["placements"] or sum(len(b["legs"]) for b in baskets)!=v["fills"]:
                    raise ValueError("accounting HOLD")
                if not math.isclose(sum(b["pnl"] for b in baskets),v["net_pnl"],abs_tol=1e-8):
                    raise ValueError("PnL HOLD")
                both=sum(b["side_type"]=="BOTH" for b in baskets)
                if oco and both:
                    raise ValueError("opposite fills in OCO")
                pair.append(dict(model="OCO" if oco else "BIDIRECTIONAL",status="TRADED" if v["fills"] else "NO_FILL" if v["placements"] else "NO_PLACEMENT",
                     pnl=v["net_pnl"],fills=v["fills"],placements=v["placements"],filled_baskets=len(v["baskets"]),
                     both=both,empty=v["empty_closes"],mdd=v["max_drawdown"]))
            comparable=pair[1]["status"]!="HOLD"
            if comparable and pair[0]["both"]==0:
                # If the baseline never executes the other side, OCO must not change results.
                if any(pair[0][k]!=pair[1][k] for k in ("pnl","fills","placements","filled_baskets","empty","mdd")):
                    raise ValueError("no-op equivalence HOLD")
            rows.append(dict(fee=fee,slip=slip,threshold=threshold,models=pair,
                paired=comparable,delta=pair[1]["pnl"]-pair[0]["pnl"] if comparable else None))
    return rows

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    rows=[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        path=root/"train"/s/h/(h+".csv")
        if path.exists():
            rows.append(dict(symbol=s,hour_utc=h,scenarios=evaluate(load_ticks(path))))
    if len(rows)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    summary=[]
    for fee,slip in COST_PROFILES:
        for threshold in (0.,2.):
            cells=[v for r in rows for v in r["scenarios"] if (v["fee"],v["slip"],v["threshold"])==(fee,slip,threshold)]
            paired=[v for v in cells if v["paired"]]
            summary.append(dict(fee=fee,slip=slip,threshold=threshold,hours=len(cells),paired=len(paired),hold=len(cells)-len(paired),
                changed_hours=sum(v["delta"]!=0 for v in paired),baseline_both=sum(v["models"][0]["both"] for v in paired),
                baseline_pnl=sum(v["models"][0]["pnl"] for v in paired) if paired else None,
                oco_pnl=sum(v["models"][1]["pnl"] for v in paired) if paired else None,
                baseline_fills=sum(v["models"][0]["fills"] for v in paired),
                oco_fills=sum(v["models"][1]["fills"] for v in paired)))
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,rows=rows,summary=summary,
        note="First-side cancellation idealized at observed quote; same-tick opposite triggers HOLD. No latency, queue or liquidity guarantee. Matched independent-hour normalized PnL only; no-fill not success, no optimization.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    result=archive(a.training)
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("OCO_PILOT "+json.dumps(result["summary"],allow_nan=False))
