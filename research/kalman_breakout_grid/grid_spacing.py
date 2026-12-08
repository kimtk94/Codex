"""Fixed, paired grid spacing hypotheses; no winner selection or live orders."""
import argparse
import json
import math
import statistics as st
from pathlib import Path
from baseline import Tick,Config,simulate,load_ticks
from adaptive_pilot import prior_atr,COST_PROFILES
from cost_gate import ratio,DESIGN_FEE,DESIGN_SLIP
from regime_features import prior_features
from basket_attribution import check_basket
from quote_quality import metrics
from warmup_readiness import timestamp
from backfill_plan import build_plan
from backfill_resume import validate_restore

MODELS=("legacy","spread6","spread8","total4","atr2")

def spacing(model,atr,spread):
    if model not in MODELS or not all(math.isfinite(x) and x>=0 for x in (atr,spread)):
        raise ValueError("invalid spacing input")
    extra=2*(DESIGN_FEE+DESIGN_SLIP)
    legacy=max(.25,atr,4*spread,4*extra)
    if model=="legacy":
        return legacy
    if model=="spread6":
        return max(legacy,6*spread)
    if model=="spread8":
        return max(legacy,8*spread)
    if model=="total4":
        return max(legacy,4*(spread+extra))
    return max(legacy,2*atr)

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats=prior_features(norm)
    atr=prior_atr(norm)
    first={}
    for t in norm:
        m=int(t.ts//60)
        if m in feats and m in atr:
            first.setdefault(m,t)
    if not first:
        raise ValueError("common warmup HOLD")
    ratios=[ratio(atr[m],t.ask-t.bid,DESIGN_FEE,DESIGN_SLIP) for m,t in first.items()]
    diagnostic=dict(eligible_minutes=len(first),
        median_spread=st.median(t.ask-t.bid for t in first.values()),
        median_atr=st.median(atr[m] for m in first),
        median_atr_to_cost=st.median(ratios),
        minutes_ratio_ge1=sum(x>=1 for x in ratios),minutes_ratio_ge2=sum(x>=2 for x in ratios))
    rows=[]
    for fee,slip in COST_PROFILES:
        cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
        for model in MODELS:
            def step_at(t):
                m=int(t.ts//60)
                if m not in feats or m not in atr:
                    return None
                return spacing(model,atr[m],t.ask-t.bid)
            trace=[]
            v=simulate(norm,cfg,step_at=step_at,trace=trace.append)
            baskets=[check_basket(b) for b in trace]
            if len(baskets)!=v["placements"] or sum(len(b["legs"]) for b in baskets)!=v["fills"]:
                raise ValueError("placement or fill reconciliation HOLD")
            if not math.isclose(sum(b["pnl"] for b in baskets),v["net_pnl"],abs_tol=1e-8):
                raise ValueError("PnL reconciliation HOLD")
            filled=[b for b in baskets if b["legs"]]
            rows.append(dict(model=model,fee=fee,slip=slip,pnl=v["net_pnl"],fills=v["fills"],
                placements=v["placements"],filled_baskets=len(filled),wins=sum(b["pnl"]>0 for b in filled),
                losses=sum(b["pnl"]<0 for b in filled),no_fill=v["empty_closes"],mdd=v["max_drawdown"],
                median_step=st.median(v["placed_steps"]) if v["placed_steps"] else None,
                gross_mid=sum(b["gross_mid"] for b in filled),spread=sum(b["spread"] for b in filled),
                status="TRADED" if filled else "NO_FILL" if v["placements"] else "NO_PLACEMENT"))
    return dict(diagnostic=diagnostic,scenarios=rows)

def aggregate(rows):
    result=[]
    for fee,slip in COST_PROFILES:
        for model in MODELS:
            vals=[v for r in rows for v in r["scenarios"] if (v["fee"],v["slip"],v["model"])==(fee,slip,model)]
            ctrl=[v for r in rows for v in r["scenarios"] if (v["fee"],v["slip"],v["model"])==(fee,slip,"legacy")]
            if len(vals)!=len(rows) or len(ctrl)!=len(rows):
                raise ValueError("paired coverage HOLD")
            pnl=sum(v["pnl"] for v in vals)
            fills=sum(v["fills"] for v in vals)
            result.append(dict(model=model,fee=fee,slip=slip,hours=len(vals),pnl=pnl,
                delta_control=pnl-sum(v["pnl"] for v in ctrl),fills=fills,
                placements=sum(v["placements"] for v in vals),filled_baskets=sum(v["filled_baskets"] for v in vals),
                wins=sum(v["wins"] for v in vals),losses=sum(v["losses"] for v in vals),
                traded_hours=sum(v["fills"]>0 for v in vals),
                positive_traded_hours=sum(v["fills"]>0 and v["pnl"]>0 for v in vals),
                pnl_per_fill=pnl/fills if fills else None))
    return result

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    rows=[]
    for row in build_plan()["rows"]:
        if row["split"]!="train":
            continue
        s,h=row["symbol"],row["hour_utc"]
        path=root/"train"/s/h/(h+".csv")
        if not path.exists():
            continue
        ticks=list(load_ticks(path))
        rows.append(dict(symbol=s,hour_utc=h,quality=metrics(ticks,timestamp(h)),**evaluate(ticks)))
    if len(rows)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,rows=rows,summary=aggregate(rows),
        by_symbol={s:aggregate([r for r in rows if r["symbol"]==s]) for s in sorted({r["symbol"] for r in rows})},
        note="Fixed spacing hypotheses, common 21-minute warmup, same frozen cost design and execution profiles. No tuning or promotion. First tick per eligible minute for opportunity diagnostic; overlapping minutes not independent. Wider spacing changes fill opportunities. Zero fills are not success. Independent-hour normalized units, no cash or portfolio returns.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("GRID_SPACING "+json.dumps(dict(summary=v["summary"],diagnostics=[dict(symbol=r["symbol"],hour_utc=r["hour_utc"],**r["diagnostic"]) for r in v["rows"]]),allow_nan=False))
