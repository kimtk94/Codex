"""Research-only reconstruction from verified source checkpoints; no automatic pin promotion."""
import json
import shutil
from pathlib import Path
from backfill_plan import build_plan
from backfill_resume import validate_restore
from backfill_runner import atomic_json, run
from training_eligibility import audit
from warmup_resume import validate_checkpoint
from warmup_readiness import report
from warmup_rebind import compare_readiness, rebind
from checkpoint_lineage import quote_inventory, compare_inventory, training_holds, warmup_holds, compare_holds

def require(ok,msg):
    if not ok: raise ValueError(msg)

def union_files(source,dest,inventory):
    for name in inventory:
        a,b=Path(source)/name,Path(dest)/name
        if b.exists():
            require(a.read_bytes()==b.read_bytes(),"source conflict: "+name)
        else:
            b.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(a,b)

def main():
    a,b,w,z=map(Path,("training180","training161","warmup55","warmup58"))
    require(validate_restore(a)==dict(reusable_uncertified=180,prior_hold=15,pending=165),"180 source count")
    require(validate_restore(b)["reusable_uncertified"]==161,"161 source count")
    for t,u,n,ready in [(a,w,55,26),(b,z,58,27)]:
        s=validate_checkpoint(t,u)
        require(s["warmup_pairs"]==n and s["readiness"]["READY_UNCERTIFIED"]==ready,"source warmup count")
    merged=Path("training182");shutil.copytree(a,merged)
    union_files(b,merged,{**quote_inventory(b),**training_holds(b)})
    # training_status is a historical acquisition report, not a new acquisition.
    # Keep original reports in separate audit and remove stale summary from reconstructed root.
    prior_reports={str(p):json.loads((p/"training_status.json").read_text()) for p in (a,b) if (p/"training_status.json").exists()}
    (merged/"training_status.json").unlink(missing_ok=True)
    require(validate_restore(merged)==dict(reusable_uncertified=182,prior_hold=16,pending=162),"union training count")
    for t in (a,b):
        compare_inventory(quote_inventory(t),quote_inventory(merged))
        compare_holds(training_holds(t),training_holds(merged))
    strict=audit(merged)
    require((strict["strict_eligible"],strict["strict_hold"])==(181,1),"strict union count")
    warm=Path("warmup60");shutil.copytree(w,warm)
    union_files(z,warm,quote_inventory(z))
    state=json.loads((warm/"warmup-workspace/state.json").read_text())
    other=json.loads((z/"warmup-workspace/state.json").read_text())
    require({k:v for k,v in state.items() if k!="holds"}=={k:v for k,v in other.items() if k!="holds"},"warmup state conflict")
    for k,v in other["holds"].items():
        require(k not in state["holds"] or state["holds"][k]==v,"warmup hold conflict")
        state["holds"][k]=v
    atomic_json(warm/"warmup-workspace/state.json",state)
    ready=report(merged,warm/"warmup-workspace/cache")
    summary=json.loads((w/"warmup-acquire.json").read_text())
    summary.update(readiness=ready["counts"],warmup_pairs=ready["warmup_pairs"],held=len(state["holds"]),attempts=0,acquired=0,failure=None,transient_retry_attempts=0,eligible_pending=0,blocked_target_blocks=0)
    atomic_json(warm/"warmup-acquire.json",summary)
    ws=validate_checkpoint(merged,warm)
    require((ws["warmup_pairs"],ws["held"],ws["readiness"]["READY_UNCERTIFIED"])==(60,12,28),"union warmup count")
    for t,u in [(a,w),(b,z)]:
        compare_inventory(quote_inventory(u),quote_inventory(warm))
        compare_holds(warmup_holds(u),warmup_holds(warm))
        compare_readiness(report(t,u/"warmup-workspace/cache"),ready)
    proof=dict(status="RECONSTRUCTED_RESEARCH_CANDIDATE_ONLY",training=validate_restore(merged),strict={"pass":181,"hold":1},warmup=ws,prior_training_reports=prior_reports,prior_warmup_reports={str(p):json.loads((p/"warmup-acquire.json").read_text()) for p in (w,z)},automatic_pin_promotion=False)
    atomic_json(Path("union-reconstruction.json"),proof)
    print("UNION_RECONSTRUCTED "+json.dumps({k:v for k,v in proof.items() if not k.startswith("prior_")},allow_nan=False))
    candidate=Path("training-next");shutil.copytree(merged,candidate)
    pending=[(r["symbol"],r["hour_utc"]) for r in build_plan()["rows"] if r["split"]=="train" and not (merged/"train"/r["symbol"]/r["hour_utc"]).exists() and not (merged/"train"/r["symbol"]/(r["hour_utc"]+".hold.json")).exists()]
    require(len(pending)==162,"pending count")
    result=run(candidate,limit=10,retry_hold=False,retry_transient=False)
    attempted=[(r["symbol"],r["hour_utc"]) for r in result["rows"] if r["status"] in ("FETCHED_UNCERTIFIED","HOLD_FETCH")]
    successes=[(r["symbol"],r["hour_utc"]) for r in result["rows"] if r["status"]=="FETCHED_UNCERTIFIED"]
    failures=[(r["symbol"],r["hour_utc"]) for r in result["rows"] if r["status"]=="HOLD_FETCH"]
    require(attempted==pending[:10] and len(successes)+len(failures)==10 and not result["counts"].get("HOLD_CORRUPT"),"attempt accounting")
    new=validate_restore(candidate)
    require(new==dict(reusable_uncertified=182+len(successes),prior_hold=16+len(failures),pending=152),"new accounting")
    require(compare_inventory(quote_inventory(merged),quote_inventory(candidate))==dict(preserved=364,added=2*len(successes)),"quote lineage")
    compare_holds(training_holds(merged),training_holds(candidate))
    strict_new=audit(candidate);require(strict_new["strict_eligible"]>=181,"strict regression")
    rebound=rebind(merged,candidate,warm,Path("warmup-next"),182,new["reusable_uncertified"],60)
    record=dict(status="EXPLORATORY_ONLY",attempted=attempted,successes=successes,failures=failures,training=new,strict={k:strict_new[k] for k in ("strict_eligible","strict_hold")},rebind=rebound,automatic_pin_promotion=False)
    atomic_json(Path("next-lineage.json"),record)
    print("UNION_NEXT10 "+json.dumps({k:v for k,v in record.items() if k!="rebind"},allow_nan=False))
if __name__=="__main__": main()
