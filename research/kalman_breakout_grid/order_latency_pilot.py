"""Frozen training-only order lifecycle stress, not broker execution evidence."""
import argparse
import json
import math
from pathlib import Path
from baseline import Config, Tick, load_ticks, simulate
from adaptive_pilot import COST_PROFILES, prior_atr
from cost_gate import DESIGN_FEE, DESIGN_SLIP, ratio, paired
from backfill_resume import validate_restore
from backfill_plan import build_plan

DELAYS = ((0,0),(100,0),(500,0),(0,100),(0,500))
THRESHOLDS = (0.,2.)

def report(root):
    coverage = validate_restore(root)
    if coverage != dict(reusable_uncertified=93, prior_hold=10, pending=257):
        raise ValueError("frozen source coverage HOLD")
    rows=[]
    for row in build_plan()["rows"]:
        if row["split"]!="train":
            continue
        h,s=row["hour_utc"],row["symbol"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        raw=list(load_ticks(p))
        controls={(x["fee"],x["slip"],x["threshold"]):x for x in paired(raw, THRESHOLDS)}
        mid=(raw[0].bid+raw[0].ask)/2
        norm=[Tick(t.ts,t.bid/mid*10000,t.ask/mid*10000) for t in raw]
        atr=prior_atr(norm)
        values=[]
        for fee,slip in COST_PROFILES:
            for threshold in THRESHOLDS:
                cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
                def step_at(t):
                    a=atr.get(int(t.ts//60))
                    if a is None:
                        return None
                    spread=t.ask-t.bid
                    v=ratio(a,spread,DESIGN_FEE,DESIGN_SLIP)
                    if threshold and (v is None or v<threshold):
                        return None
                    return max(.25,a,4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
                control=controls[fee,slip,threshold]
                for activation,cancel in DELAYS:
                    r=simulate(norm,cfg,step_at=step_at,activation_latency_ms=activation,cancel_latency_ms=cancel)
                    if not math.isfinite(r["net_pnl"]) or r["fills"]!=sum(b["fills"] for b in r["baskets"]):
                        raise ValueError("fill accounting HOLD")
                    if not activation and not cancel:
                        if (r["fills"]!=control["fills"] or r["placements"]!=control["placements"]
                            or not math.isclose(r["net_pnl"],control["pnl"],abs_tol=1e-9)):
                            raise ValueError("zero-delay parity HOLD")
                    values.append(dict(fee=fee,slip=slip,threshold=threshold,activation_ms=activation,
                        cancel_ms=cancel,pnl=r["net_pnl"],fills=r["fills"],placements=r["placements"],
                        late_fills=r.get("late_fills",0),cancel_requests=len(r.get("cancel_requests",[])),
                        cancel_censored=r.get("cancel_censored",0),activation_wait_ticks=r.get("activation_wait_ticks",0),
                        delta_vs_control=r["net_pnl"]-control["pnl"]))
        rows.append(dict(symbol=s,hour_utc=h,scenarios=values))
    if len(rows)!=93 or len({(r["symbol"],r["hour_utc"]) for r in rows})!=93:
        raise ValueError("hour inventory HOLD")
    groups={}
    for row in rows:
        for v in row["scenarios"]:
            k=(row["symbol"],v["fee"],v["slip"],v["threshold"],v["activation_ms"],v["cancel_ms"])
            groups.setdefault(k,[]).append(v)
    summary=[]
    for k,v in sorted(groups.items()):
        valid=[x for x in v if not x["cancel_censored"]]
        summary.append(dict(zip(("symbol","fee","slip","threshold","activation_ms","cancel_ms"),k),
            hours=len(v),uncensored_hours=len(valid),censored_hours=len(v)-len(valid),
            fills=sum(x["fills"] for x in valid),late_fills=sum(x["late_fills"] for x in valid),
            cancel_requests=sum(x["cancel_requests"] for x in v),
            traded_hours=sum(x["fills"]>0 for x in valid),
            pnl=sum(x["pnl"] for x in valid),
            paired_delta=sum(x["delta_vs_control"] for x in valid)))
    return dict(status="EXPLORATORY_ONLY",source_artifact=15349054378,
        source_digest="sha256:cbe469ba524fb510d5b8e383fb4a90e5eb4a1aadf5af5e1db4dba42744c8aff8",
        source_coverage=coverage,scenario_count=sum(len(r["scenarios"]) for r in rows),
        zero_delay_parity=93*len(COST_PROFILES)*len(THRESHOLDS),rows=rows,summary=summary,
        note="Activation delay from placement; cancel delay from basket close intent, liquidation at first quote at/after cancel acknowledgment. Pre-ack fills allowed, cap remains hard. Censored cancellation excluded from aggregates and paired deltas. No queue, partial fill, OCO or combined exit delay model. Independent hours, no OOS, no selection.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=report(a.root)
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("ORDER_LATENCY_93H "+json.dumps({k:r[k] for k in ("scenario_count","zero_delay_parity","summary")},allow_nan=False))
