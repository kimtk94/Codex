"""Arithmetic cost attribution on exact frozen cost-gate scenarios; research only."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from baseline import Config, Tick, load_ticks, simulate
from adaptive_pilot import COST_PROFILES, prior_atr
from cost_gate import DESIGN_FEE, DESIGN_SLIP, ratio, THRESHOLDS
from basket_attribution import check_basket
from backfill_resume import validate_restore

def key(s,h,v):
    return s,h,v["fee"],v["slip"],v["threshold"]

def reconcile(r, trace, control):
    if len(trace)!=r["placements"] or sum(len(b["legs"]) for b in trace)!=r["fills"]:
        raise ValueError("trace inventory HOLD")
    if r["fills"]!=control["fills"] or r["placements"]!=control["placements"] or not math.isclose(r["net_pnl"],control["pnl"],abs_tol=1e-8):
        raise ValueError("frozen control parity HOLD")
    baskets=[check_basket(b) for b in trace]
    fields=("gross_mid","spread","slippage","fee","pnl")
    totals={k:sum(b[k] for b in baskets) for k in fields}
    if not math.isclose(totals["pnl"],r["net_pnl"],abs_tol=1e-8):
        raise ValueError("trace PnL HOLD")
    filled=[b for b in baskets if b["legs"]]
    return dict(**totals,fills=r["fills"],placements=r["placements"],
                filled_baskets=len(filled),wins=sum(b["status"]=="WIN" for b in filled),
                losses=sum(b["status"]=="LOSS" for b in filled),
                flat=sum(b["status"]=="FLAT" for b in filled),
                cost_overrun=sum(b["attribution"]=="COST_OVERRUN" for b in filled),
                negative_mid_move=sum(b["attribution"]=="NEGATIVE_MID_MOVE" for b in filled))

def report(root,control,diagnostic=None):
    expected=dict(reusable_uncertified=93,prior_hold=10,pending=257)
    if validate_restore(root)!=expected or control["source_artifact_id"]!=15349054378 or control["result"]["source_coverage"]!=expected:
        raise ValueError("source identity HOLD")
    rows=control["result"]["rows"]
    if len(rows)!=93 or len({(r["symbol"],r["hour_utc"]) for r in rows})!=93:
        raise ValueError("source inventory HOLD")
    results=[]
    for row in rows:
        s,h=row["symbol"],row["hour_utc"]
        if row["split"]!="train" or row["status"]!="EXPLORATORY_ONLY":
            raise ValueError("training boundary HOLD")
        refs={key(s,h,v):v for v in row["scenarios"]}
        if len(refs)!=8 or len(row["scenarios"])!=8:
            raise ValueError("scenario inventory HOLD")
        raw=list(load_ticks(root/"train"/s/h/(h+".csv")))
        base=(raw[0].bid+raw[0].ask)/2
        norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in raw]
        atr=prior_atr(norm)
        for fee,slip in COST_PROFILES:
            for threshold in THRESHOLDS:
                cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
                def step_at(t):
                    a=atr.get(int(t.ts//60))
                    if a is None:
                        return None
                    spread=t.ask-t.bid
                    v=ratio(a,spread,DESIGN_FEE,DESIGN_SLIP)
                    if threshold>0 and (v is None or v<threshold):
                        return None
                    return max(.25,a,4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
                trace=[]
                r=simulate(norm,cfg,step_at=step_at,trace=trace.append)
                result=dict(symbol=s,hour_utc=h,fee_profile=fee,slip_profile=slip,threshold=threshold,
                    **reconcile(r,trace,refs[(s,h,fee,slip,threshold)]))
                if diagnostic is not None:
                    result["diagnostic"]=diagnostic(trace,cfg)
                results.append(result)
    if len(results)!=744:
        raise ValueError("result count HOLD")
    groups=defaultdict(list)
    for r in results:
        groups[(r["symbol"],r["fee_profile"],r["slip_profile"],r["threshold"])].append(r)
    summary=[]
    fields=("gross_mid","spread","slippage","fee","pnl","fills","placements","filled_baskets","wins","losses","flat","cost_overrun","negative_mid_move")
    for k,v in sorted(groups.items()):
        summary.append(dict(zip(("symbol","fee_profile","slip_profile","threshold"),k),
            hours=len(v),**{f:sum(x[f] for x in v) for f in fields}))
    return dict(status="EXPLORATORY_ONLY",source_artifact_id=15349054378,control_artifact_id=15350960614,
        scenario_count=len(results),rows=results,summary=summary,
        note="Arithmetic attribution on actual simulated path; gross mid move is not frictionless counterfactual PnL. Normalized independent hours, zero latency, no OOS, no selection.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("control",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=report(a.root,json.loads(a.control.read_text()))
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("COST_ATTRIBUTION_93H "+json.dumps(dict(scenarios=r["scenario_count"],summary=r["summary"]),allow_nan=False))
