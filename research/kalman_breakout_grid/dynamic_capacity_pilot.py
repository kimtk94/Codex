"""Training-only frozen placement capacity ablation; no trading APIs."""
import argparse
import json
import math
from collections import defaultdict,Counter
from pathlib import Path
from baseline import Config,Tick,load_ticks,simulate
from adaptive_pilot import COST_PROFILES,prior_atr
from cost_gate import DESIGN_FEE,DESIGN_SLIP,ratio
from cost_attribution_pilot import reconcile
from stop_geometry_pilot import diagnose
from backfill_resume import validate_restore

BUDGETS=(None, .5, 1.)

def capacity(spread,cfg,fraction):
    if not math.isfinite(spread) or spread<0 or not math.isfinite(fraction) or not 0<fraction<=1:
        raise ValueError("invalid capacity budget")
    cost=cfg.units*(spread+2*(cfg.fee_per_unit_side+cfg.slippage))
    # Strict inequality; no widening of stop. Bounded enumeration avoids rounding of floor.
    return max((n for n in range(cfg.max_positions+1) if n*cost < fraction*cfg.stop),default=0)

def report(root,control):
    expected=dict(reusable_uncertified=93,prior_hold=10,pending=257)
    if validate_restore(root)!=expected or control["source_artifact_id"]!=15349054378 or control["result"]["source_coverage"]!=expected:
        raise ValueError("source identity HOLD")
    rows=control["result"]["rows"]
    if len(rows)!=93 or len({(r["symbol"],r["hour_utc"]) for r in rows})!=93:
        raise ValueError("inventory HOLD")
    out=[]
    for row in rows:
        s,h=row["symbol"],row["hour_utc"]
        if row["split"]!="train" or row["status"]!="EXPLORATORY_ONLY":
            raise ValueError("training boundary HOLD")
        refs={(v["fee"],v["slip"],v["threshold"]):v for v in row["scenarios"]}
        raw=list(load_ticks(root/"train"/s/h/(h+".csv")))
        base=(raw[0].bid+raw[0].ask)/2
        norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in raw]
        atr=prior_atr(norm)
        for fee,slip in COST_PROFILES:
            for threshold in (0.,2.):
                cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
                def step_at(t):
                    a=atr.get(int(t.ts//60))
                    spread=t.ask-t.bid
                    v=None if a is None else ratio(a,spread,DESIGN_FEE,DESIGN_SLIP)
                    if a is None or (threshold and (v is None or v<threshold)):
                        return None
                    return max(.25,a,4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
                ref=refs[fee,slip,threshold]
                for fraction in BUDGETS:
                    trace=[]
                    cap=None if fraction is None else lambda t:capacity(t.ask-t.bid,cfg,fraction)
                    r=simulate(norm,cfg,step_at=step_at,trace=trace.append,capacity_at=cap)
                    a=reconcile(r,trace,ref if cap is None else dict(fills=r["fills"],placements=r["placements"],pnl=r["net_pnl"]))
                    caps=r.get("placed_capacities",[cfg.max_positions]*r["placements"])
                    if len(caps)!=len(trace) or any(not 1<=n<=cfg.max_positions or len(b["legs"])>n for n,b in zip(caps,trace)):
                        raise ValueError("capacity inventory HOLD")
                    if cap is not None and any(n!=capacity(b["placement"]["spread"],cfg,fraction) for n,b in zip(caps,trace)):
                        raise ValueError("placement budget HOLD")
                    d=diagnose(trace,cfg)
                    out.append(dict(symbol=s,hour_utc=h,fee_profile=fee,slip_profile=slip,threshold=threshold,
                        policy="control" if fraction is None else str(fraction),**a,
                        cap_hist=dict(Counter(caps)),capacity_skips=r.get("capacity_skips",0),
                        immediate_cost_stops=d["zero_mid_stop_cost_ge_limit"],delta=r["net_pnl"]-ref["pnl"]))
    if len(out)!=1116:
        raise ValueError("scenario count HOLD")
    groups=defaultdict(list)
    for r in out:
        groups[(r["symbol"],r["fee_profile"],r["slip_profile"],r["threshold"],r["policy"])].append(r)
    fields=("pnl","gross_mid","spread","fee","slippage","fills","placements","filled_baskets","wins","losses","capacity_skips","immediate_cost_stops","delta")
    summary=[]
    for k,v in sorted(groups.items()):
        hist=Counter()
        for x in v: hist.update(x["cap_hist"])
        summary.append(dict(zip(("symbol","fee_profile","slip_profile","threshold","policy"),k),hours=len(v),
            traded_hours=sum(x["fills"]>0 for x in v),cap_hist=dict(hist),**{f:sum(x[f] for x in v) for f in fields}))
    return dict(status="EXPLORATORY_ONLY",source_artifact_id=15349054378,control_artifact_id=15350960614,
        scenario_count=len(out),control_parity=372,rows=out,summary=summary,
        note="Post-hoc training-only placement capacity; observed costs may change after placement. Cap frozen per basket, stop unchanged, no fill-time veto. Budget is transaction-cost estimate, not maximum loss guarantee. Existing idealized aggregate cap/cancel model; no OOS, selection or production.")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("control",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=report(a.root,json.loads(a.control.read_text()))
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("CAPACITY_93H "+json.dumps(dict(scenarios=r["scenario_count"],parity=r["control_parity"],summary=r["summary"]),allow_nan=False))
