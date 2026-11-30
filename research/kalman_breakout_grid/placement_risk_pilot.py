"""Training-only placement risk budget ablation; never suppress resting fills."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from baseline import Config, Tick, load_ticks, simulate
from adaptive_pilot import COST_PROFILES, prior_atr
from cost_gate import DESIGN_FEE, DESIGN_SLIP, ratio
from cost_attribution_pilot import reconcile
from stop_geometry_pilot import diagnose
from backfill_resume import validate_restore

POLICIES=("control","single_leg","full_capacity")

def allowed(spread,cfg,policy):
    if policy not in POLICIES or not math.isfinite(spread) or spread<0:
        raise ValueError("invalid risk gate")
    if policy=="control":
        return True
    n=1 if policy=="single_leg" else cfg.max_positions
    cost=n*cfg.units*(spread+2*(cfg.fee_per_unit_side+cfg.slippage))
    return cost<cfg.stop

def report(root,control):
    expected=dict(reusable_uncertified=93,prior_hold=10,pending=257)
    if validate_restore(root)!=expected or control["source_artifact_id"]!=15349054378 or control["result"]["source_coverage"]!=expected:
        raise ValueError("source identity HOLD")
    rows=control["result"]["rows"]
    if len(rows)!=93 or len({(r["symbol"],r["hour_utc"]) for r in rows})!=93:
        raise ValueError("inventory HOLD")
    results=[]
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
                control_pnl=refs[fee,slip,threshold]["pnl"]
                for policy in POLICIES:
                    counts=dict(risk_reject=0,atr_or_cost_reject=0)
                    def step_at(t):
                        a=atr.get(int(t.ts//60))
                        spread=t.ask-t.bid
                        v=None if a is None else ratio(a,spread,DESIGN_FEE,DESIGN_SLIP)
                        if a is None or (threshold and (v is None or v<threshold)):
                            counts["atr_or_cost_reject"]+=1
                            return None
                        if not allowed(spread,cfg,policy):
                            counts["risk_reject"]+=1
                            return None
                        return max(.25,a,4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
                    trace=[]
                    r=simulate(norm,cfg,step_at=step_at,trace=trace.append)
                    if r["warmup_skips"]!=sum(counts.values()):
                        raise ValueError("gate accounting HOLD")
                    ref=refs[fee,slip,threshold] if policy=="control" else dict(fills=r["fills"],placements=r["placements"],pnl=r["net_pnl"])
                    a=reconcile(r,trace,ref)
                    d=diagnose(trace,cfg)
                    results.append(dict(symbol=s,hour_utc=h,fee_profile=fee,slip_profile=slip,threshold=threshold,policy=policy,
                        **a,**counts,immediate_cost_stops=d["zero_mid_stop_cost_ge_limit"],delta=r["net_pnl"]-control_pnl))
    if len(results)!=1116:
        raise ValueError("scenario count HOLD")
    groups=defaultdict(list)
    for r in results:
        groups[(r["symbol"],r["fee_profile"],r["slip_profile"],r["threshold"],r["policy"])].append(r)
    fields=("pnl","gross_mid","spread","fee","slippage","fills","placements","filled_baskets","wins","losses","risk_reject","immediate_cost_stops","delta")
    summary=[dict(zip(("symbol","fee_profile","slip_profile","threshold","policy"),k),hours=len(v),
        traded_hours=sum(x["fills"]>0 for x in v),**{f:sum(x[f] for x in v) for f in fields}) for k,v in sorted(groups.items())]
    return dict(status="EXPLORATORY_ONLY",source_artifact_id=15349054378,control_artifact_id=15350960614,
        scenario_count=len(results),control_parity=372,rows=results,summary=summary,
        note="Post-hoc training-only risk geometry hypothesis. Reject placement if observed round-trip cost at current quote >= unchanged basket stop for one leg or max capacity. Execution costs used as assumed known; future spread and fill paths may change. No suppression of resting fills, no stop widening, no selection or OOS. Full capacity bound is conservative at current quote, not a guarantee.")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("control",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=report(a.root,json.loads(a.control.read_text()))
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("RISK_GATE_93H "+json.dumps(dict(scenarios=r["scenario_count"],parity=r["control_parity"],summary=r["summary"]),allow_nan=False))
