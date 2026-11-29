"""Replay fixed archived quote data without external provider requests."""
import argparse
import hashlib
import json
import statistics
from pathlib import Path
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

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    symbols=("EURUSD","USDJPY")
    by={}
    expected={f"{d}T{h}" for d in ("2024-01-15","2024-06-12","2024-10-18") for h in ("01","10","15")}
    for symbol in symbols:
        by[symbol]={f.stem:f for f in a.root.rglob("*.csv") if f.parent.name==symbol}
        if not set(by[symbol])<=expected:
            raise ValueError("unexpected hour")
    common=set.intersection(*(set(v) for v in by.values()))
    if common!=expected-{"2024-01-15T10"}:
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
        output["symbols"][s]={"filters":summarize(ev),"hour_metrics":[rows[s][h] for h in matched],
                              "event_details":[events[s][h] for h in matched]}
        print("FILTER_SUMMARY "+s+" "+json.dumps(summarize(ev),allow_nan=False),flush=True)
    a.out.write_text(json.dumps(output,indent=2,allow_nan=False)+"\n")
    print("MATCHED_REPLAY "+json.dumps({"matched_hours":matched,"errors":errors}),flush=True)
    if not matched:
        raise SystemExit("no quality-matched hours")

if __name__=="__main__":
    main()
