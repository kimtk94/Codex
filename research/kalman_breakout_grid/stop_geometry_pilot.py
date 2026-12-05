"""Diagnose fixed net stop versus transaction costs; no policy changes."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from basket_attribution import check_basket
from cost_attribution_pilot import report

FIELDS=("filled","stop","same_timestamp_stop","zero_mid_same_timestamp_stop",
        "zero_mid_stop_cost_ge_limit","same_timestamp_stop_pnl",
        "zero_mid_stop_cost_ge_limit_pnl","stop_pnl","filled_pnl")

def diagnose(trace,cfg):
    out={k:0 for k in FIELDS}
    for raw in trace:
        b=check_basket(raw)
        legs=b["legs"]
        if not legs:
            continue
        out["filled"]+=1
        out["filled_pnl"]+=b["pnl"]
        if b["reason"]!="stop":
            continue
        out["stop"]+=1
        out["stop_pnl"]+=b["pnl"]
        if not math.isclose(b["end"],min(x["fill_ts"] for x in legs),rel_tol=0,abs_tol=1e-9):
            continue
        out["same_timestamp_stop"]+=1
        out["same_timestamp_stop_pnl"]+=b["pnl"]
        if not all(math.isclose(x["gross_mid"],0.,rel_tol=0,abs_tol=1e-8) for x in legs):
            continue
        out["zero_mid_same_timestamp_stop"]+=1
        costs=b["spread"]+b["fee"]+b["slippage"]
        if costs+1e-8>=cfg.stop:
            out["zero_mid_stop_cost_ge_limit"]+=1
            out["zero_mid_stop_cost_ge_limit_pnl"]+=b["pnl"]
    return out

def audit(root,control):
    r=report(root,control,diagnostic=diagnose)
    groups=defaultdict(list)
    for row in r["rows"]:
        d=row["diagnostic"]
        if d["filled"]!=row["filled_baskets"] or not math.isclose(d["filled_pnl"],row["pnl"],abs_tol=1e-8):
            raise ValueError("diagnostic accounting HOLD")
        if not 0<=d["zero_mid_stop_cost_ge_limit"]<=d["zero_mid_same_timestamp_stop"]<=d["same_timestamp_stop"]<=d["stop"]<=d["filled"]:
            raise ValueError("diagnostic nesting HOLD")
        groups[(row["symbol"],row["fee_profile"],row["slip_profile"],row["threshold"])].append(d)
    summary=[dict(zip(("symbol","fee_profile","slip_profile","threshold"),k),
                  **{f:sum(x[f] for x in vals) for f in FIELDS}) for k,vals in sorted(groups.items())]
    return dict(status="EXPLORATORY_ONLY",scenario_count=r["scenario_count"],source_artifact_id=r["source_artifact_id"],
                control_artifact_id=r["control_artifact_id"],summary=summary,rows=r["rows"],
                note="Same timestamp is not necessarily the same quote event. Zero gross mid on every leg plus stop reason and cost >= fixed basket stop is an arithmetic diagnostic, not counterfactual proof. No strategy changes, selection or OOS.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("control",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=audit(a.root,json.loads(a.control.read_text()))
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("STOP_GEOMETRY_93H "+json.dumps(dict(scenarios=r["scenario_count"],summary=r["summary"]),allow_nan=False))
