"""Explicit, bounded same-training warmup continuation, anchored to verified 39h.
No automatic source discovery, retries, scoring, OOS or production writes.
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from warmup_chain import check_run, require_job, select_artifact
from pinned_warmup_rebind import full_page, select_pinned
from warmup_resume import validate_checkpoint
from training_eligibility import audit
from checkpoint_lineage import quote_inventory, compare_inventory, warmup_holds, compare_holds
from warmup_rebind import compare_readiness
from warmup_readiness import report
from backfill_runner import atomic_json

REPO="kimtk94/Codex"
BRANCH="research/kalman-breakout-grid-tick-v1"
TRAIN_ID=15390852768
TRAIN_DIGEST="367829d7f4f4cf311eb07ec24d6fa29a8adb766d37892a9af2a45cd4a8c12483"
ANCHOR_RUN=46600183463
ANCHOR_ID=15463601560
ANCHOR_DIGEST="29ac2a7459061be32a9d41abb717fd75adb01cfa231b0e15953f5d9c48bf3b7f"
ANCHOR_LINEAGE_ID=15462979255
ANCHOR_LINEAGE_DIGEST="24d7cee78b8d8000d89c7d62559c7625e9f56968b9ebafb1128b467bd8b538d2"
LABEL=re.compile(r"grid-warmup-next-([1-9][0-9]{0,14})-([1-9][0-9]{0,14})")
JOB="training-pinned-warmup-next-136h"
CANDIDATE="training-pinned-warmup-next-candidate"
LINEAGE="training-pinned-warmup-next-lineage"

def parse_label(label):
    m=LABEL.fullmatch(label)
    if not m:
        raise ValueError("explicit source run and artifact label required")
    return tuple(map(int,m.groups()))

def read(path):
    return json.loads(Path(path).read_text())

def verify_transition(old,new,record,oq,nq,oh,nh,readiness):
    quotes=compare_inventory(oq,nq)
    holds=compare_holds(oh,nh)
    if (record["status"]!="EXPLORATORY_ONLY" or record["training_artifact"]!=TRAIN_ID
        or record["old"]!=old or record["new"]!=new or record["quotes"]!=quotes
        or record["holds"]!=dict(holds,recovery_compatible=[],retry_counter_advanced=[])
        or record["readiness"]!=readiness
        or new["warmup_pairs"]-old["warmup_pairs"] not in (0,1,2)
        or quotes["added"]!=2*(new["warmup_pairs"]-old["warmup_pairs"])
        or holds["added"] not in (0,1)):
        raise ValueError("bounded continuation lineage HOLD")

def prepare(repo,branch,label):
    if (repo,branch)!=(REPO,BRANCH):
        raise ValueError("repository/branch HOLD")
    rid,aid=parse_label(label)
    def api(path):
        return json.loads(subprocess.check_output(["gh","api",f"repos/{repo}/actions/{path}"],timeout=120))
    def download(aid,digest,dest):
        subprocess.run([sys.executable,str(Path(__file__).with_name("verified_artifact.py")),
                        repo,str(aid),"sha256:"+digest,dest],check=True,timeout=180)
    def source(runid):
        r=api(f"runs/{runid}")
        check_run(r,repo,branch)
        if r["id"]!=runid or r["conclusion"] not in ("success","failure"):
            raise ValueError("source run identity HOLD")
        jobs=full_page(api(f"runs/{runid}/jobs?per_page=100"),"jobs")
        items=full_page(api(f"runs/{runid}/artifacts?per_page=100"),"artifacts")
        if runid==ANCHOR_RUN:
            if r["conclusion"]!="success" or r["head_sha"]!="3b4fb9352a1c9bd3ff42b0aabcc2f63cdf8ca8e5":
                raise ValueError("anchor run HOLD")
            require_job(jobs,{"training-pinned-warmup-retry-136h"})
            a=select_pinned(items,"training-pinned-warmup-retry-candidate",ANCHOR_ID,ANCHOR_DIGEST)
            l=select_pinned(items,"training-pinned-warmup-retry-lineage",ANCHOR_LINEAGE_ID,ANCHOR_LINEAGE_DIGEST)
        else:
            require_job(jobs,{JOB},"Verify quote lineage and HOLD transitions")
            a=select_artifact(items,CANDIDATE)
            l=select_artifact(items,LINEAGE)
        return r,a,l

    anchor_run,anchor,anchor_lineage=source(ANCHOR_RUN)
    download(TRAIN_ID,TRAIN_DIGEST,"new-training")
    download(ANCHOR_ID,ANCHOR_DIGEST,"anchor-warmup")
    download(ANCHOR_LINEAGE_ID,ANCHOR_LINEAGE_DIGEST,"anchor-lineage")
    t=Path("new-training")
    anc=Path("anchor-warmup")
    base=validate_checkpoint(t,anc)
    al=read("anchor-lineage/warmup-chain-lineage.json")
    strict=audit(t)
    if (strict["strict_eligible"]!=135 or strict["strict_hold"]!=1
        or base["warmup_pairs"]!=39 or base["held"]!=6 or base["readiness"]["READY_UNCERTIFIED"]!=18
        or al["status"]!="EXPLORATORY_ONLY" or al["training_artifact"]!=TRAIN_ID or al["new"]!=base
        or al["parent_warmup_artifact"]!=15462992770):
        raise ValueError("anchor proof HOLD")
    r,a,l=source(rid)
    if a["id"]!=aid:
        raise ValueError("explicit candidate identity HOLD")
    dest=Path("rebound-warmup")
    if rid==ANCHOR_RUN:
        shutil.copytree(anc,dest)
    else:
        download(a["id"],a["digest"][7:],str(dest))
        download(l["id"],l["digest"][7:],"source-lineage")
        proof=read("source-lineage/warmup-chain-rebind.json")
        record=read("source-lineage/warmup-chain-lineage.json")
        if (proof["anchor_run"]!=ANCHOR_RUN or proof["anchor_artifact"]!=ANCHOR_ID
            or proof["training_artifact"]!=TRAIN_ID or proof["status"]!="EXPLORATORY_ONLY"
            or record["parent_warmup_artifact"]!=proof["parent_warmup_artifact"]):
            raise ValueError("source proof anchor HOLD")
        prid=proof["source_run"]
        if type(prid) is not int or not 0<prid<rid:
            raise ValueError("source chronology HOLD")
        pr,pa,pl=source(prid)
        if pa["id"]!=proof["parent_warmup_artifact"] or pa["digest"]!=proof["parent_digest"] or pl["id"]!=proof["source_lineage_artifact"]:
            raise ValueError("parent identity HOLD")
        parent=Path("parent-warmup")
        if prid==ANCHOR_RUN:
            shutil.copytree(anc,parent)
        else:
            download(pa["id"],pa["digest"][7:],str(parent))
        p=validate_checkpoint(t,parent)
        n=validate_checkpoint(t,dest)
        verify_transition(p,n,record,quote_inventory(parent),quote_inventory(dest),warmup_holds(parent),warmup_holds(dest),
            compare_readiness(report(t,parent/"warmup-workspace/cache"),report(t,dest/"warmup-workspace/cache")))
    current=validate_checkpoint(t,dest)
    compare_inventory(quote_inventory(anc),quote_inventory(dest))
    compare_holds(warmup_holds(anc),warmup_holds(dest))
    if current["warmup_pairs"]<39 or current["readiness"]["READY_UNCERTIFIED"]<18:
        raise ValueError("anchor regression HOLD")
    shutil.copytree(dest,"candidate-warmup")
    atomic_json(Path("warmup-chain-rebind.json"),dict(status="EXPLORATORY_ONLY",training_artifact=TRAIN_ID,
        anchor_run=ANCHOR_RUN,anchor_artifact=ANCHOR_ID,source_run=rid,source_conclusion=r["conclusion"],
        parent_warmup_artifact=aid,parent_digest=a["digest"],source_lineage_artifact=l["id"],source_inventory=current))
    print("WARMUP_NEXT_SOURCE "+json.dumps({"run":rid,"artifact":aid,"inventory":current},allow_nan=False))

if __name__=="__main__":
    if len(sys.argv)!=4:
        raise SystemExit("usage: warmup_next.py repo branch label")
    prepare(*sys.argv[1:])
