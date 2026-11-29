"""Link causal regime snapshots to observed directional breakout outcomes.
No fitted thresholds, orders, portfolio returns or grid basket claims.
"""
import argparse
import json
import math
import statistics as st
from collections import defaultdict
from pathlib import Path
from baseline import load_ticks
from backfill_plan import build_plan
from backfill_resume import validate_restore
from event_study import study,HORIZONS
from regime_features import prior_features
from regime_audit import classify
from adaptive_pilot import COST_PROFILES

EXTRA_COSTS=tuple(2*(f+s) for f,s in COST_PROFILES)

def link(ticks):
    ticks=list(ticks)
    features=prior_features(ticks)
    result=study(ticks)
    rows=[]
    for e in result["events"]:
        f=features.get(int(e["signal_utc"]//60))
        trend,vol=classify(f) if f is not None else ("HOLD_WARMUP","HOLD_WARMUP")
        for h in HORIZONS:
            label=e["labels"].get(str(h),{})
            row=dict(signal_utc=e["signal_utc"],side=e["side"],horizon_seconds=h,
                     trend=trend,volatility=vol,features=f,
                     status="HOLD",reason=label.get("reason",e.get("entry_hold_reason","unobserved")))
            if label.get("status")=="OBSERVED":
                ret,mfe,mae=(label[k] for k in ("quote_return_bps","mfe_bps","mae_bps"))
                if not all(math.isfinite(x) for x in (ret,mfe,mae)) or not mae<=ret<=mfe:
                    raise ValueError("outcome accounting HOLD")
                row.update(status="OBSERVED",reason=None,quote_return_bps=ret,
                           mfe_bps=mfe,mae_bps=mae,reverted=label["reverted"],
                           entry_spread_bps=e["entry_spread_bps"],
                           net=[dict(extra_roundtrip_bps=c,return_bps=ret-c,
                                     outcome="WIN" if ret>c else "LOSS" if ret<c else "FLAT")
                                for c in EXTRA_COSTS])
            rows.append(row)
    if len(rows)!=len(result["events"])*len(HORIZONS):
        raise ValueError("event horizon count mismatch")
    return dict(events=len(result["events"]),rejected_prior_gap=result["rejected_prior_gap"],rows=rows)

def summarize(rows,keys):
    groups=defaultdict(list)
    for row in rows:
        groups[tuple(row[k] for k in keys)].append(row)
    output=[]
    for key,group in sorted(groups.items()):
        valid=[r for r in group if r["status"]=="OBSERVED"]
        for i,c in enumerate(EXTRA_COSTS):
            returns=[r["net"][i]["return_bps"] for r in valid]
            output.append(dict(zip(keys,key),extra_roundtrip_bps=c,signals=len(group),
                observed=len(valid),hold=len(group)-len(valid),
                wins=sum(v>0 for v in returns),losses=sum(v<0 for v in returns),
                flat=sum(v==0 for v in returns),
                mean_net_bps=st.mean(returns) if returns else None,
                median_mfe_bps=st.median(r["mfe_bps"] for r in valid) if valid else None,
                median_mae_bps=st.median(r["mae_bps"] for r in valid) if valid else None,
                reversions=sum(r["reverted"] for r in valid),
                reversion_rate=sum(r["reverted"] for r in valid)/len(valid) if valid else None))
    return output

def archive(root):
    root=Path(root)
    coverage=validate_restore(root)
    hours,rows=[],[]
    for r in build_plan()["rows"]:
        if r["split"]!="train":
            continue
        s,h=r["symbol"],r["hour_utc"]
        p=root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        result=link(load_ticks(p))
        hours.append(dict(symbol=s,hour_utc=h,events=result["events"],
                          rejected_prior_gap=result["rejected_prior_gap"]))
        rows.extend(dict(v,symbol=s,hour_utc=h) for v in result["rows"])
    if len(hours)!=coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,hours=hours,rows=rows,
        by_regime=summarize(rows,("symbol","trend","horizon_seconds")),
        pooled=summarize(rows,("trend","horizon_seconds")),
        note="Directional event outcomes, not grid basket PnL. Quote return already includes bid/ask; extra costs are assumed commission and slippage. MFE/MAE before extra costs. Regime snapshot uses completed minutes; event study enforces its own short-window gap limits, not full 120m continuity. Missing outcomes never become wins/losses. Pooled groups mix instruments and are descriptive only; no inference or selection.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    result=archive(a.training)
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("REGIME_OUTCOMES "+json.dumps(dict(status=result["status"],hours=result["hours"],
        pooled=result["pooled"],events=sum(h["events"] for h in result["hours"])),allow_nan=False))
