"""Training-only basket timeout sensitivity; unchanged stop-entry simulator."""
import argparse
import json
import math
import statistics
from collections import Counter
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks
from adaptive_pilot import prior_atr, COST_PROFILES
from regime_features import prior_features
from grid_spacing import spacing
from directional_grid import SPACING
from contrarian_grid import direction
from backfill_plan import build_plan
from basket_attribution import check_basket
from backfill_resume import validate_restore

MODELS=("both","kalman_sign","reverse_slope")
HORIZONS=(5,10,15,30)

def trace_stats(baskets, horizon):
    filled=[b for b in baskets if b["legs"]]
    truncated=[b for b in baskets if b["reason"]=="end_of_sample"]
    # End-of-sample forced closes are real observed replay outcomes, not discarded.
    short=[b for b in truncated if b["end"]-b["start"]<horizon*60]
    return dict(close_reasons=dict(Counter(b["reason"] for b in baskets)),
        filled_close_reasons=dict(Counter(b["reason"] for b in filled)),
        end_sample_baskets=len(truncated),short_end_sample_baskets=len(short),
        short_end_sample_filled=sum(bool(b["legs"]) for b in short),
        short_end_sample_pnl=sum(b["pnl"] for b in short),
        mfe=[b["mfe"] for b in filled],mae=[b["mae"] for b in filled],
        filled_basket_seconds=[b["end"]-b["start"] for b in filled])

def evaluate(ticks,horizon):
    if type(horizon) is not int or horizon not in HORIZONS:
        raise ValueError("invalid horizon")
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats,atr=prior_features(norm),prior_atr(norm)
    eligible=set(feats)&set(atr)
    if not eligible:
        raise ValueError("warmup HOLD")
    rows=[]
    for fee,slip in COST_PROFILES:
        for space in SPACING:
            cfg=Config(2.,11,1.,fee,slip,10.,10.,horizon*60.,120.,.25,11,120000.)
            for model in MODELS:
                def step_at(t):
                    m=int(t.ts//60)
                    return spacing(space,atr[m],t.ask-t.bid) if m in eligible else None
                def side_at(t):
                    return direction(model,feats.get(int(t.ts//60)))
                trace=[]
                v=simulate(norm,cfg,step_at=step_at,trace=trace.append,
                    direction_at=None if model=="both" else side_at)
                baskets=[check_basket(b) for b in trace]
                if len(baskets)!=v["placements"] or sum(len(b["legs"]) for b in baskets)!=v["fills"]:
                    raise ValueError("fill accounting HOLD")
                if not math.isclose(sum(b["pnl"] for b in baskets),v["net_pnl"],abs_tol=1e-8):
                    raise ValueError("PnL accounting HOLD")
                if model!="both" and any(l["side"]!=direction(model,feats[int(b["start"]//60)]) for b in baskets for l in b["legs"]):
                    raise ValueError("direction leakage HOLD")
                filled=[b for b in baskets if b["legs"]]
                rows.append(dict(horizon=horizon,model=model,spacing=space,fee=fee,slip=slip,pnl=v["net_pnl"],
                    fills=v["fills"],placements=v["placements"],filled=len(filled),
                    wins=sum(b["pnl"]>0 for b in filled),losses=sum(b["pnl"]<0 for b in filled),
                    long_fills=sum(b["long_fills"] for b in filled),short_fills=sum(b["short_fills"] for b in filled),
                    mdd=v["max_drawdown"],status="TRADED" if filled else "NO_FILL" if v["placements"] else "NO_PLACEMENT",
                    gross_mid=sum(b["gross_mid"] for b in filled),spread_cost=sum(b["spread"] for b in filled),
                    fee_cost=sum(b["fee"] for b in filled),slip_cost=sum(b["slippage"] for b in filled),
                    **trace_stats(baskets,horizon)))
    return rows

def aggregate(rows):
    out=[]
    for horizon in HORIZONS:
        for fee,slip in COST_PROFILES:
            for space in SPACING:
                for model in MODELS:
                    vals=[v for r in rows for v in r["scenarios"] if (v["horizon"],v["fee"],v["slip"],v["spacing"],v["model"])==(horizon,fee,slip,space,model)]
                    if len(vals)!=len(rows):
                        raise ValueError("paired coverage HOLD")
                    sums={k:sum(v[k] for v in vals) for k in ("pnl","fills","placements","filled","wins","losses","gross_mid","spread_cost","fee_cost","slip_cost","end_sample_baskets","short_end_sample_baskets","short_end_sample_filled","short_end_sample_pnl")}
                    if not math.isclose(sums["pnl"],sums["gross_mid"]-sums["spread_cost"]-sums["fee_cost"]-sums["slip_cost"],abs_tol=1e-8):
                        raise ValueError("cost reconciliation HOLD")
                    reasons=Counter()
                    filled_reasons=Counter()
                    for v in vals:
                        reasons.update(v["close_reasons"])
                        filled_reasons.update(v["filled_close_reasons"])
                    if sum(reasons.values())!=sums["placements"] or sum(filled_reasons.values())!=sums["filled"]:
                        raise ValueError("close accounting HOLD")
                    def median(k):
                        x=[a for v in vals for a in v[k]]
                        return statistics.median(x) if x else None
                    out.append(dict(horizon=horizon,model=model,spacing=space,fee=fee,slip=slip,hours=len(vals),
                        traded_hours=sum(v["fills"]>0 for v in vals),worst_hour_mdd=max((v["mdd"] for v in vals),default=None),
                        median_mfe=median("mfe"),median_mae=median("mae"),median_basket_seconds=median("filled_basket_seconds"),
                        close_reasons=dict(reasons),filled_close_reasons=dict(filled_reasons),**sums))
    return out

def run(root,reference):
    root=Path(root)
    cov=validate_restore(root)
    ref=json.loads(Path(reference).read_text())
    if cov!={"reusable_uncertified":13,"prior_hold":7,"pending":340} or ref["coverage"]!=cov:
        raise ValueError("frozen coverage HOLD")
    index={(h["symbol"],h["hour_utc"]):h for h in ref["rows"]}
    if len(index)!=13 or len(ref["rows"])!=13:
        raise ValueError("reference coverage HOLD")
    rows=[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        ticks=list(load_ticks(p))
        vals=[v for horizon in HORIZONS for v in evaluate(ticks,horizon)]
        old={(v["model"],v["spacing"],v["fee"],v["slip"]):v for v in index[(s,h)]["scenarios"]}
        for v in vals:
            if v["horizon"]==5:
                prior=old[(v["model"],v["spacing"],v["fee"],v["slip"])]
                if any(v[k]!=prior[k] for k in prior):
                    raise ValueError("five-minute baseline mismatch HOLD")
        rows.append(dict(symbol=s,hour_utc=h,scenarios=vals))
    if len(rows)!=13 or sum(len(r["scenarios"]) for r in rows)!=624:
        raise ValueError("scenario coverage HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=cov,rows=rows,summary=aggregate(rows),
        by_symbol={s:aggregate([r for r in rows if r["symbol"]==s]) for s in sorted({r["symbol"] for r in rows})},
        note="Timeout measured from basket placement, not first fill. All hours liquidate at last observed quote; end-sample shortened windows are explicitly counted and included in PnL. Different timeout paths are not matched individual trades. No parameter selection, no OOS. MFE/MAE from observed filled basket marks; worst hour MDD is not portfolio MDD.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root")
    p.add_argument("reference")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=run(a.root,a.reference)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("TIMEOUT_GRID "+json.dumps(v["summary"],allow_nan=False))
