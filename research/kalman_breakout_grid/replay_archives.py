"""Replay fixed archived quote data without external provider requests."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path
from datetime import datetime, timezone
from compare_hours import evaluate
from event_study import study
from baseline import load_ticks

def validate(path,symbol):
    manifest=json.loads(path.with_suffix(".manifest.json").read_text())
    if manifest["symbol"]!=symbol or manifest["hour"][:13]!=path.stem:
        raise ValueError("manifest identity mismatch")
    if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest["csv_sha256"]:
        raise ValueError("CSV hash mismatch")
    ticks=list(load_ticks(path))
    if len(ticks)!=manifest["rows"]:
        raise ValueError("row count mismatch")
    start=datetime.strptime(path.stem,"%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp()
    if not ticks or any(not start<=t.ts<start+3600 for t in ticks):
        raise ValueError("quote outside manifest hour")
    return ticks

def summarize(events):
    results={}
    filters={"all":lambda e:True,
             "aligned_kalman":lambda e:e["side"]*e["features"]["kalman_slope_bps"]>0,
             "er_ge_0_5":lambda e:e["features"]["er_5min"]>=.5,
             "prior_kalman":lambda e:e["side"]*e["prior_features"]["kalman_slope_bps"]>0,
             "prior_er_ge_0_5":lambda e:e["prior_features"]["er_5min"]>=.5,
             "prior_kalman_and_er":lambda e:e["side"]*e["prior_features"]["kalman_slope_bps"]>0
                        and e["prior_features"]["er_5min"]>=.5}
    for name,fn in filters.items():
        group=[e for e in events if fn(e)]
        results[name]={}
        for h in ("30","60","300"):
            labels=[e["labels"].get(h,{}) for e in group]
            valid=[x for x in labels if x.get("status")=="OBSERVED"]
            vals=[x["quote_return_bps"] for x in valid]
            results[name][h]=dict(signals=len(group),observed=len(valid),hold=len(group)-len(valid),
                mean_quote_bps=statistics.mean(vals) if vals else None,
                mean_after_assumed_extra_0_7bp=statistics.mean(vals)-.7 if vals else None,
                cost_sensitivity_bps={str(c):statistics.mean(vals)-c if vals else None
                                      for c in (0.,.3,.7,1.5,3.)},
                observed_fraction=len(valid)/len(group) if group else None,
                coverage_of_all_signals=len(group)/len(events) if events else None,
                revert_rate=sum(x["reverted"] for x in valid)/len(valid) if valid else None,
                status="EXPLORATORY_ONLY")
    return results

def grid_summary(hours):
    groups={}
    for hour in hours:
        for s in hour["scenarios"]:
            key=(s["step_bps"],s["fee_bps_side"],s["slippage_bps_side"])
            groups.setdefault(key,[]).append(s)
    return [dict(step_bps=k[0],fee_bps_side=k[1],slippage_bps_side=k[2],
                 hours=len(v),sum_independent_hour_pnl=sum(x["net_pnl"] for x in v),
                 positive_hours=sum(x["net_pnl"]>0 for x in v),
                 total_fills=sum(x["fills"] for x in v),
                 total_baskets=sum(x["baskets"] for x in v),
                 worst_hour_mdd=max(x["max_drawdown"] for x in v))
            for k,v in sorted(groups.items())]

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--include-gold",action="store_true")
    a=p.parse_args()
    symbols=("EURUSD","USDJPY","XAUUSD") if a.include_gold else ("EURUSD","USDJPY")
    by={}
    expected={f"{d}T{h}" for d in ("2024-01-15","2024-06-12","2024-10-18") for h in ("01","10","15")}
    for symbol in symbols:
        files=[f for f in a.root.rglob("*.csv") if f.parent.name==symbol]
        by[symbol]={f.stem:f for f in files}
        if len(files)!=len(by[symbol]):
            raise ValueError("duplicate symbol-hour archive")
        if not set(by[symbol])<=expected:
            raise ValueError("unexpected hour")
    common=set.intersection(*(set(v) for v in by.values()))
    missing={"2024-01-15T10"}
    if a.include_gold:
        missing.update(("2024-01-15T01","2024-10-18T15"))
    if common!=expected-missing:
        raise ValueError("unexpected matched-hour set")
    rows={s:{} for s in symbols}
    events={s:{} for s in symbols}
    errors=[]
    for hour in sorted(common):
        for s in symbols:
            f=by[s][hour]
            try:
                ticks=validate(f,s)
                rows[s][hour]=evaluate(f,s)
                events[s][hour]=study(ticks)
            except (ValueError,KeyError,OSError) as exc:
                errors.append(dict(symbol=s,hour=hour,error=str(exc)))
    matched=sorted(set.intersection(*(set(rows[s]) & set(events[s]) for s in symbols)))
    output={"status":"EXPLORATORY_ONLY","source_run":46264493985,
            "matched_hours":matched,"excluded_hours":sorted(expected-set(matched)),
            "errors":errors,"symbols":{}}
    for s in symbols:
        ev=[e for h in matched for e in events[s][h]["events"]]
        grid=grid_summary([rows[s][h] for h in matched])
        output["symbols"][s]={"filters":summarize(ev),"grid_summary":grid,"hour_metrics":[rows[s][h] for h in matched],
                              "event_details":[events[s][h] for h in matched]}
        print("GRID_SUMMARY "+s+" "+json.dumps(grid,allow_nan=False),flush=True)
        print("FILTER_SUMMARY "+s+" "+json.dumps(summarize(ev),allow_nan=False),flush=True)
    a.out.write_text(json.dumps(output,indent=2,allow_nan=False)+"\n")
    print("MATCHED_REPLAY "+json.dumps({"matched_hours":matched,"errors":errors}),flush=True)
    if not matched:
        raise SystemExit("no quality-matched hours")

if __name__=="__main__":
    main()
