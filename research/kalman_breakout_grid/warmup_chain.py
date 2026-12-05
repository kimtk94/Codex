"""Explicit same-branch source selection for research-only warmup chaining."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from backfill_resume import validate_restore
from warmup_resume import validate_checkpoint
from warmup_rebind import rebind, compare_readiness
from warmup_readiness import report
from checkpoint_lineage import quote_inventory,compare_inventory,warmup_holds,warmup_recoveries
from backfill_runner import atomic_json

WORKFLOW=".github/workflows/kalman-breakout-grid-research.yml"
LABEL=re.compile(r"grid-warmup-chain-([1-9][0-9]{0,14})-([1-9][0-9]{0,14})")

def parse_label(label):
    m=LABEL.fullmatch(label)
    if not m:
        raise ValueError("invalid explicit source label")
    return tuple(map(int,m.groups()))

def check_run(run,repo,branch):
    if (run.get("status")!="completed" or run.get("event")!="pull_request"
        or run.get("head_branch")!=branch
        or (run.get("head_repository") or {}).get("full_name")!=repo
        or str(run.get("path","")).split("@")[0]!=WORKFLOW):
        raise ValueError("source run boundary HOLD")

def select_artifact(items,name):
    vals=[a for a in items if a.get("name")==name and a.get("expired") is False]
    if len(vals)!=1:
        raise ValueError("artifact identity HOLD")
    a=vals[0]
    if type(a.get("id")) is not int or a["id"]<=0 or not re.fullmatch(r"sha256:[0-9a-f]{64}",str(a.get("digest",""))):
        raise ValueError("artifact digest HOLD")
    return a

def require_job(jobs,names,step=None):
    # GitHub reports skipped conditional siblings as completed jobs too.
    # Only ignore explicitly skipped jobs; ambiguous executed sources still HOLD.
    vals=[j for j in jobs if j.get("name") in names and j.get("status")=="completed"
          and j.get("conclusion")!="skipped"]
    if len(vals)!=1:
        raise ValueError("source job identity HOLD")
    j=vals[0]
    if step is None:
        if j.get("conclusion")!="success":
            raise ValueError("training source job HOLD")
    elif j.get("conclusion") not in ("success","failure") or not any(
        s.get("name")==step and s.get("conclusion")=="success" for s in j.get("steps",[])):
        raise ValueError("warmup lineage step HOLD")

def prepare(repo,branch,label):
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",repo) or branch!="research/kalman-breakout-grid-tick-v1":
        raise ValueError("repository/branch HOLD")
    training_run,warmup_run=parse_label(label)
    def api(path):
        return json.loads(subprocess.check_output(["gh","api",f"repos/{repo}/actions/{path}"],timeout=120))
    def run_data(rid):
        run=api(f"runs/{rid}")
        check_run(run,repo,branch)
        jobs=api(f"runs/{rid}/jobs?per_page=100")
        artifacts=api(f"runs/{rid}/artifacts?per_page=100")
        if jobs["total_count"]>100 or artifacts["total_count"]>100:
            raise ValueError("source pagination HOLD")
        return jobs["jobs"],artifacts["artifacts"]
    def download(a,dest):
        subprocess.run([sys.executable,str(Path(__file__).with_name("verified_artifact.py")),
                        repo,str(a["id"]),a["digest"],dest],check=True,timeout=180)
    tj,ta=run_data(training_run)
    require_job(tj,{"training-backfill-resume"})
    new=select_artifact(ta,"training-backfill-smoke")
    wj,wa=run_data(warmup_run)
    require_job(wj,{"training-warmup-resume-103h","training-warmup-chain"},
                "Verify quote lineage and HOLD transitions")
    candidates=[a for a in wa if a.get("name") in ("training-warmup-candidate-103h","training-warmup-candidate-chain") and a.get("expired") is False]
    if len(candidates)!=1:
        raise ValueError("warmup source candidate HOLD")
    name=candidates[0]["name"]
    warm=select_artifact(wa,name)
    suffix=name.removeprefix("training-warmup-candidate-")
    audit=select_artifact(wa,"training-warmup-lineage-"+suffix)
    download(audit,"source-lineage")
    prior=json.loads((Path("source-lineage")/("warmup-"+suffix+"-lineage.json")).read_text())
    old_id=prior.get("training_artifact")
    if prior.get("status")!="EXPLORATORY_ONLY" or type(old_id) is not int or old_id<=0:
        raise ValueError("lineage training binding HOLD")
    oldmeta=api(f"artifacts/{old_id}")
    oldrun=(oldmeta.get("workflow_run") or {}).get("id")
    if type(oldrun) is not int or oldrun<=0:
        raise ValueError("prior training run HOLD")
    oj,oa=run_data(oldrun)
    require_job(oj,{"training-backfill-resume"})
    old=select_artifact(oa,"training-backfill-smoke")
    if old["id"]!=old_id:
        raise ValueError("prior training artifact HOLD")
    download(old,"old-training")
    download(new,"new-training")
    download(warm,"prior-warmup")
    oldcov,newcov=validate_restore("old-training"),validate_restore("new-training")
    wc=validate_checkpoint("old-training","prior-warmup")
    if wc!=prior.get("new"):
        raise ValueError("warmup lineage summary mismatch")
    result=rebind("old-training","new-training","prior-warmup","rebound-warmup",
                  oldcov["reusable_uncertified"],newcov["reusable_uncertified"],wc["warmup_pairs"])
    result.update(training_artifact=new["id"],parent_training_artifact=old["id"],
                  parent_warmup_artifact=warm["id"],source_lineage_artifact=audit["id"],
                  source_digests=dict(training=new["digest"],prior_training=old["digest"],warmup=warm["digest"],lineage=audit["digest"]))
    atomic_json(Path("warmup-chain-rebind.json"),result)
    print("WARMUP_CHAIN_REBIND "+json.dumps(result,allow_nan=False))

def lineage():
    t,a,b=map(Path,("new-training","rebound-warmup","candidate-warmup"))
    source=json.loads(Path("warmup-chain-rebind.json").read_text())
    old,new=quote_inventory(a),quote_inventory(b)
    p,q=validate_checkpoint(t,a),validate_checkpoint(t,b)
    if q["warmup_pairs"]-p["warmup_pairs"] not in (0,1,2):
        raise ValueError("acquisition bound HOLD")
    out=dict(status="EXPLORATORY_ONLY",training_artifact=source["training_artifact"],
             parent_warmup_artifact=source["parent_warmup_artifact"],old=p,new=q,
             quotes=compare_inventory(old,new),holds=warmup_recoveries(warmup_holds(a),warmup_holds(b),old,new),
             readiness=compare_readiness(report(t,a/"warmup-workspace/cache"),report(t,b/"warmup-workspace/cache")))
    atomic_json(Path("warmup-chain-lineage.json"),out)
    print("WARMUP_CHAIN_LINEAGE "+json.dumps(out,allow_nan=False))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("prepare")
    for name in ("repo","branch","label"): a.add_argument(name)
    sub.add_parser("lineage")
    a=p.parse_args()
    if a.action=="prepare": prepare(a.repo,a.branch,a.label)
    else: lineage()
