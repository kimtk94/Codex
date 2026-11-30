"""Exploratory contrarian-direction ablation; unchanged stop-entry simulator."""
import argparse
import json
import math
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks
from adaptive_pilot import prior_atr, COST_PROFILES
from regime_features import prior_features
from grid_spacing import spacing
from directional_grid import SPACING, archive
from basket_attribution import check_basket
from backfill_resume import validate_restore

MODELS=("both","kalman_sign","reverse_slope","reverse_innovation")

def direction(model,f):
    if model not in MODELS or model=="both":
        raise ValueError("direction model")
    if f is None:
        return 0
    x=f["kalman_innovation_bps" if model=="reverse_innovation" else "kalman_slope_bps"]
    if not math.isfinite(x):
        raise ValueError("invalid signal")
    sign=1 if x>0 else -1 if x<0 else 0
    return sign if model=="kalman_sign" else -sign

def evaluate(ticks):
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
            cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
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
                rows.append(dict(model=model,spacing=space,fee=fee,slip=slip,pnl=v["net_pnl"],
                    fills=v["fills"],placements=v["placements"],filled=len(filled),
                    wins=sum(b["pnl"]>0 for b in filled),losses=sum(b["pnl"]<0 for b in filled),
                    long_fills=sum(b["long_fills"] for b in filled),short_fills=sum(b["short_fills"] for b in filled),
                    mdd=v["max_drawdown"],status="TRADED" if filled else "NO_FILL" if v["placements"] else "NO_PLACEMENT",
                    gross_mid=sum(b["gross_mid"] for b in filled),spread_cost=sum(b["spread"] for b in filled),
                    fee_cost=sum(b["fee"] for b in filled),slip_cost=sum(b["slippage"] for b in filled)))
    return rows

def aggregate(rows):
    out=[]
    for fee,slip in COST_PROFILES:
        for space in SPACING:
            def get(model):
                v=[x for h in rows for x in h["scenarios"] if (x["model"],x["spacing"],x["fee"],x["slip"])==(model,space,fee,slip)]
                if len(v)!=len(rows):
                    raise ValueError("paired coverage HOLD")
                return v
            for model in MODELS:
                v=get(model)
                sums={k:sum(x[k] for x in v) for k in ("pnl","fills","placements","filled","wins","losses","gross_mid","spread_cost","fee_cost","slip_cost")}
                if not math.isclose(sums["pnl"],sums["gross_mid"]-sums["spread_cost"]-sums["fee_cost"]-sums["slip_cost"],abs_tol=1e-8):
                    raise ValueError("cost reconciliation HOLD")
                out.append(dict(model=model,spacing=space,fee=fee,slip=slip,hours=len(v),
                    traded_hours=sum(x["fills"]>0 for x in v),delta_both=sums["pnl"]-sum(x["pnl"] for x in get("both")),
                    delta_follow=sums["pnl"]-sum(x["pnl"] for x in get("kalman_sign")),**sums))
    return out

def run(root,reference):
    root=Path(root)
    cov=validate_restore(root)
    if cov!={"reusable_uncertified":13,"prior_hold":7,"pending":340}:
        raise ValueError("frozen coverage HOLD")
    prior=archive(root)
    ref=json.loads(Path(reference).read_text())
    if prior["summary"]!=ref["cumulative"]:
        raise ValueError("reference replay HOLD")
    rows=[]
    for h in prior["rows"]:
        s,t=h["symbol"],h["hour_utc"]
        v=evaluate(load_ticks(root/"train"/s/t/(t+".csv")))
        old={(x["model"],x["spacing"],x["fee"],x["slip"]):x for x in h["scenarios"]}
        for x in v:
            if x["model"] in ("both","kalman_sign"):
                y=old[(x["model"],x["spacing"],x["fee"],x["slip"])]
                if any(x[k]!=y[k] for k in y):
                    raise ValueError("unchanged control HOLD")
        rows.append(dict(symbol=s,hour_utc=t,scenarios=v))
    if sum(len(r["scenarios"]) for r in rows)!=208:
        raise ValueError("scenario count HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=cov,rows=rows,summary=aggregate(rows),
        by_symbol={s:aggregate([r for r in rows if r["symbol"]==s]) for s in sorted({r["symbol"] for r in rows})},
        note="Reverse slope and reverse innovation are post-hoc training hypotheses, not certified mean reversion. Stop-entry, not limit-entry. Unchanged 300s basket timeout, common spread design; no tuning or OOS. Independent-hour normalized PnL, no-fill is not success.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root")
    p.add_argument("reference")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=run(a.root,a.reference)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("CONTRARIAN_GRID "+json.dumps(v["summary"],allow_nan=False))
