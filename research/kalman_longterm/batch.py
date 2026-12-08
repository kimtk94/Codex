"""Four independent horizon processes, common hashed vendor snapshot, aggregate reports only."""
import concurrent.futures, json, pathlib, shutil, sys, platform
import pandas as pd
import numpy as np
import requests
from pilot import analyze, dump, POLICY, HORIZONS, RULES, CORE, CONTEXT, sha

def run_horizon(h):
    analyze(pathlib.Path("data"),pathlib.Path("work")/str(h),horizon=h)
    return h

def main():
    report=pathlib.Path("reports");report.mkdir(exist_ok=True)
    manifest=pathlib.Path("data/data_manifest.json")
    if not manifest.exists():raise RuntimeError("NO_INPUT_MANIFEST")
    shutil.copyfile(manifest,report/"data_manifest.json")
    m=json.loads(manifest.read_text())
    if m["ready"]!=26 or {r["symbol"] for r in m["symbols"] if r["status"]=="RESEARCH_GRADE"}!=set(CORE+CONTEXT):
        dump(report/"batch_receipt.json",{**POLICY,"status":"DATA_COVERAGE_HOLD","ready":m["ready"],"expected":26,"cells":0})
        raise RuntimeError("DATA_COVERAGE_HOLD")
    # Source quality audit, no replacement of vendor inputs.
    vix_info={"status":"CBOE_UNAVAILABLE_HOLD"}
    if m["source_probes"]["cboe_vix"]["status"]=="FORMAT_PASS":
        file=pathlib.Path("data/cboe_vix.csv")
        if sha(file)!=m["source_probes"]["cboe_vix"]["sha256"]:raise RuntimeError("CBOE_HASH_MISMATCH")
        spy=pd.read_csv("data/SPY.csv",parse_dates=["date"]).set_index("date")
        y=pd.read_csv("data/INDEX_VIX.csv",parse_dates=["date"]).set_index("date").close
        c=pd.read_csv(file);c["date"]=pd.to_datetime(c.DATE,format="%m/%d/%Y")
        c=c.set_index("date").CLOSE
        v=pd.DataFrame({"vendor":y.reindex(spy.index),"cboe":c.reindex(spy.index)})
        delta=(v.vendor-v.cboe).abs().dropna()
        vix_info={"status":"COMPARED_NOT_CERTIFIED","sessions":len(v),"matched":len(delta),"vendor_missing":int(v.vendor.isna().sum()),"cboe_missing":int(v.cboe.isna().sum()),"mean_abs_difference":float(delta.mean()) if len(delta) else None,"max_abs_difference":float(delta.max()) if len(delta) else None,"difference_gt_0_05":int((delta>.05).sum())}
    dump(report/"vix_crosscheck.json",vix_info)
    results=[];failures=[]
    with concurrent.futures.ProcessPoolExecutor(max_workers=4) as ex:
        pending={ex.submit(run_horizon,h):h for h in HORIZONS}
        for f in concurrent.futures.as_completed(pending):
            h=pending[f]
            try:
                f.result()
                summary=json.loads((pathlib.Path("work")/str(h)/"summary.json").read_text())
                results.extend(summary["results"])
                for p in (pathlib.Path("work")/str(h)).glob("*_annual.json"):
                    shutil.copyfile(p,report/p.name)
            except Exception as e:failures.append({"horizon":h,"error":str(e)[:400]})
    expected={(h,r,0,c) for h in HORIZONS for r in RULES for c in (20,40,80)}|{(h,"logistic",y,c) for h in HORIZONS for y in (3,5,7) for c in (20,40,80)}
    actual={(r["horizon"],r["model"],r["train_years"],r["cost_bp"]) for r in results}
    receipt={**POLICY,"status":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD" if actual==expected and len(results)==len(expected) and not failures else "INCOMPLETE_HOLD","source_manifest_sha256":sha(manifest),"expected_scenarios":32,"expected_cost_cells":96,"actual_cost_cells":len(results),"completed_scenarios":len({r["scenario"] for r in results}),"failures":failures,"missing_cells":[list(x) for x in sorted(expected-actual)],"runtime":{"python":platform.python_version(),"pandas":pd.__version__,"numpy":np.__version__,"requests":requests.__version__},"results":results}
    dump(report/"batch_receipt.json",receipt)
    pd.DataFrame(results).to_csv(report/"summary.csv",index=False)
    print("BATCH",receipt["status"],receipt["completed_scenarios"],len(results),flush=True)
    if receipt["status"]!="EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD":sys.exit(2)
if __name__=="__main__":main()
