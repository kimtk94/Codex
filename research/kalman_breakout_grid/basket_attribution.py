"""Research-only grid basket attribution, using unchanged simulator decisions."""
import argparse
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path
from baseline import Tick,Config,simulate,load_ticks
from adaptive_pilot import prior_atr,COST_PROFILES
from cost_gate import ratio,DESIGN_FEE,DESIGN_SLIP
from regime_features import prior_features
from regime_audit import classify
from backfill_plan import build_plan
from backfill_resume import validate_restore

def check_basket(b):
    legs=b["legs"]
    total=lambda k:sum(x[k] for x in legs)
    gross,spread,slip,fee=map(total,("gross_mid","spread","slippage","fee"))
    if not math.isclose(gross-spread-slip-fee,b["pnl"],rel_tol=1e-9,abs_tol=1e-8) or not math.isclose(total("net"),b["pnl"],rel_tol=1e-9,abs_tol=1e-8):
        raise ValueError("basket reconciliation HOLD")
    if any(x[k]<-1e-10 for x in legs for k in ("spread","slippage","fee")):
        raise ValueError("negative cost")
    sides={x["side"] for x in legs}
    status="NO_FILL" if not legs else "WIN" if b["pnl"]>0 else "LOSS" if b["pnl"]<0 else "FLAT"
    cause="NO_FILL" if not legs else "NOT_LOSS" if status!="LOSS" else "COST_OVERRUN" if gross>=0 else "NEGATIVE_MID_MOVE"
    return dict(b,gross_mid=gross,spread=spread,slippage=slip,fee=fee,status=status,
                attribution=cause,side_type="BOTH" if len(sides)==2 else "LONG" if sides=={1} else "SHORT" if sides=={-1} else "NONE",
                long_fills=sum(x["side"]==1 for x in legs),short_fills=sum(x["side"]==-1 for x in legs))

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats=prior_features(norm)
    atr=prior_atr(norm)
    result=[]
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
            trace=[]
            v=simulate(norm,cfg,step_at=step_at,trace=trace.append)
            # Trace must not alter any existing simulator output.
            if v!=simulate(norm,cfg,step_at=step_at):
                raise ValueError("trace changed execution")
            if len(trace)!=v["placements"] or sum(len(b["legs"]) for b in trace)!=v["fills"]:
                raise ValueError("placement/fill accounting HOLD")
            if not math.isclose(sum(b["pnl"] for b in trace),v["net_pnl"],abs_tol=1e-8):
                raise ValueError("PnL reconciliation HOLD")
            rows=[]
            for raw in trace:
                b=check_basket(raw)
                f=feats[int(b["start"]//60)]
                trend,vol=classify(f)
                rows.append(dict(b,trend=trend,volatility=vol,features=f,fee_profile=fee,slip_profile=slip,threshold=threshold))
            result.append(dict(fee=fee,slip=slip,threshold=threshold,placements=v["placements"],fills=v["fills"],pnl=v["net_pnl"],baskets=rows))
    return result

def aggregate(rows,keys):
    groups=defaultdict(list)
    for b in rows:
        groups[tuple(b[k] for k in keys)].append(b)
    out=[]
    for key,group in sorted(groups.items()):
        filled=[b for b in group if b["legs"]]
        out.append(dict(zip(keys,key),placements=len(group),filled=len(filled),no_fill=len(group)-len(filled),
            wins=sum(b["status"]=="WIN" for b in filled),losses=sum(b["status"]=="LOSS" for b in filled),
            flat=sum(b["status"]=="FLAT" for b in filled),both_sides=sum(b["side_type"]=="BOTH" for b in filled),
            cost_overrun=sum(b["attribution"]=="COST_OVERRUN" for b in filled),
            negative_mid_move=sum(b["attribution"]=="NEGATIVE_MID_MOVE" for b in filled),
            pnl=sum(b["pnl"] for b in filled),gross_mid=sum(b["gross_mid"] for b in filled),
            spread=sum(b["spread"] for b in filled),slippage=sum(b["slippage"] for b in filled),
            fee=sum(b["fee"] for b in filled),
            median_mfe=st.median(b["mfe"] for b in filled) if filled else None,
            median_mae=st.median(b["mae"] for b in filled) if filled else None))
    return out

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    hours,rows=[],[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        path=root/"train"/s/h/(h+".csv")
        if not path.exists():
            continue
        vals=evaluate(load_ticks(path))
        hours.append(dict(symbol=s,hour_utc=h,scenarios=[{k:v for k,v in x.items() if k!="baskets"} for x in vals]))
        rows.extend(dict(b,symbol=s,hour_utc=h) for x in vals for b in x["baskets"])
    if len(hours)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,hours=hours,baskets=rows,
                by_regime=aggregate(rows,("symbol","trend","fee_profile","slip_profile","threshold")),
                by_side=aggregate(rows,("side_type","fee_profile","slip_profile","threshold")),
                note="Common 21-minute causal regime warmup; normalized independent-hour basket units, not cash or portfolio returns. Attribution is arithmetic, not counterfactual causality. MFE/MAE are observed marked basket PnL after first fill; costs can change execution path. No-fill never wins. No optimization.")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=archive(a.training)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("BASKET_ATTRIBUTION "+json.dumps(dict(status=v["status"],hours=len(v["hours"]),by_side=v["by_side"]),allow_nan=False))
