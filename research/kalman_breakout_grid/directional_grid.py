"""Paired causal directional-grid hypotheses, training only."""
import argparse
import json
import math
from pathlib import Path
from baseline import Tick,Config,simulate,load_ticks
from adaptive_pilot import prior_atr,COST_PROFILES
from regime_features import prior_features
from regime_audit import classify
from grid_spacing import spacing
from basket_attribution import check_basket
from backfill_plan import build_plan
from backfill_resume import validate_restore

MODELS=("both","kalman_sign","kalman_regime","regime_both")
SPACING=("legacy","spread8")

def direction(model,f):
    if model not in MODELS:
        raise ValueError("unknown direction model")
    if f is None:
        return 0
    slope=f["kalman_slope_bps"]
    if not math.isfinite(slope):
        raise ValueError("invalid slope")
    if model=="kalman_sign":
        return 1 if slope>0 else -1 if slope<0 else 0
    trend,_=classify(f)
    return 1 if trend=="TREND_UP" else -1 if trend=="TREND_DOWN" else 0

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats=prior_features(norm)
    atr=prior_atr(norm)
    eligible=set(feats)&set(atr)
    if not eligible:
        raise ValueError("warmup HOLD")
    rows=[]
    for fee,slip in COST_PROFILES:
        for space in SPACING:
            cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
            for model in MODELS:
                def step_at(t):
                    m=int(t.ts//60)
                    if m not in eligible:
                        return None
                    if model=="regime_both" and direction(model,feats[m])==0:
                        return None
                    return spacing(space,atr[m],t.ask-t.bid)
                def side_at(t):
                    return direction(model,feats.get(int(t.ts//60)))
                trace=[]
                v=simulate(norm,cfg,step_at=step_at,trace=trace.append,
                           direction_at=side_at if model in ("kalman_sign","kalman_regime") else None)
                baskets=[check_basket(b) for b in trace]
                if len(baskets)!=v["placements"] or sum(len(b["legs"]) for b in baskets)!=v["fills"]:
                    raise ValueError("placement accounting HOLD")
                if not math.isclose(sum(b["pnl"] for b in baskets),v["net_pnl"],abs_tol=1e-8):
                    raise ValueError("PnL accounting HOLD")
                if model in ("kalman_sign","kalman_regime"):
                    for b in baskets:
                        side=direction(model,feats[int(b["start"]//60)])
                        if any(l["side"]!=side for l in b["legs"]):
                            raise ValueError("direction leakage HOLD")
                filled=[b for b in baskets if b["legs"]]
                rows.append(dict(model=model,spacing=space,fee=fee,slip=slip,pnl=v["net_pnl"],
                    fills=v["fills"],placements=v["placements"],filled=len(filled),
                    wins=sum(b["pnl"]>0 for b in filled),losses=sum(b["pnl"]<0 for b in filled),
                    long_fills=sum(b["long_fills"] for b in filled),short_fills=sum(b["short_fills"] for b in filled),
                    mdd=v["max_drawdown"],status="TRADED" if filled else "NO_FILL" if v["placements"] else "NO_PLACEMENT"))
    return rows

def aggregate(rows):
    out=[]
    for fee,slip in COST_PROFILES:
        for space in SPACING:
            for model in MODELS:
                vals=[v for r in rows for v in r["scenarios"] if (v["fee"],v["slip"],v["spacing"],v["model"])==(fee,slip,space,model)]
                ctrl=[v for r in rows for v in r["scenarios"] if (v["fee"],v["slip"],v["spacing"],v["model"])==(fee,slip,space,"both")]
                if len(vals)!=len(rows) or len(ctrl)!=len(rows):
                    raise ValueError("paired coverage HOLD")
                pnl=sum(v["pnl"] for v in vals)
                fills=sum(v["fills"] for v in vals)
                out.append(dict(model=model,spacing=space,fee=fee,slip=slip,hours=len(vals),pnl=pnl,
                    delta_control=pnl-sum(v["pnl"] for v in ctrl),fills=fills,
                    placements=sum(v["placements"] for v in vals),
                    wins=sum(v["wins"] for v in vals),losses=sum(v["losses"] for v in vals),
                    traded_hours=sum(v["fills"]>0 for v in vals),
                    positive_hours=sum(v["fills"]>0 and v["pnl"]>0 for v in vals),
                    pnl_per_fill=pnl/fills if fills else None))
    return out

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
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,rows=rows,summary=aggregate(rows),
        by_symbol={s:aggregate([r for r in rows if r["symbol"]==s]) for s in sorted({r["symbol"] for r in rows})},
        note="Direction frozen at placement using completed minutes, common warmup and cost design. Regime-both separates gate from directional restriction. Spread8 is a previously inspected training candidate, not independent evidence. No optimization or certification; normalized independent-hour PnL, no-fill is not success.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("DIRECTIONAL_GRID "+json.dumps(v["summary"],allow_nan=False))
