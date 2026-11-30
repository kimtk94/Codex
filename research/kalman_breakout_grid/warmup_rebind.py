"""Rebind validated warmup checkpoint to expanded training inventory without fetching."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path
from backfill_resume import validate_restore
from warmup_resume import validate_checkpoint
from warmup_readiness import report
from checkpoint_lineage import (quote_inventory,compare_inventory,training_holds,
                                training_recoveries,warmup_holds,compare_holds)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def compare_readiness(old,new):
    before={(r["symbol"],r["hour_utc"]):r for r in old["rows"]}
    after={(r["symbol"],r["hour_utc"]):r for r in new["rows"]}
    if len(before)!=len(old["rows"]) or len(after)!=len(new["rows"]) or set(before)!=set(after):
        raise ValueError("readiness inventory HOLD")
    for k,r in before.items():
        v=after[k]
        if r.get("target_present") and not v.get("target_present"):
            raise ValueError("target removed HOLD")
        if r["status"] in ("READY_UNCERTIFIED","HOLD_CALENDAR","HOLD_CONTINUITY") and r!=v:
            raise ValueError("prior readiness changed HOLD")
    return dict(new_target_present=sum(bool(v.get("target_present")) and not before[k].get("target_present") for k,v in after.items()),
                ready_added=sum(v["status"]=="READY_UNCERTIFIED" and before[k]["status"]!="READY_UNCERTIFIED" for k,v in after.items()),
                ready_preserved=sum(r["status"]=="READY_UNCERTIFIED" for r in before.values()))

def rebind(old_training,new_training,source,destination,expected_old=88,expected_new=98,expected_warmup=20):
    roots=[Path(p).resolve() for p in (old_training,new_training,source,destination)]
    if len(set(roots))!=4 or any(a in b.parents for a in roots for b in roots if a!=b):
        raise ValueError("independent roots required")
    old_training,new_training,source,destination=map(Path,(old_training,new_training,source,destination))
    if destination.exists() or destination.is_symlink():
        raise ValueError("destination exists")
    old,new=validate_restore(old_training),validate_restore(new_training)
    if not 0 < expected_old <= expected_new <= 360 or old["reusable_uncertified"]!=expected_old or new["reusable_uncertified"]!=expected_new:
        raise ValueError("frozen training count HOLD")
    prior=validate_checkpoint(old_training,source)
    if prior["warmup_pairs"]!=expected_warmup:
        raise ValueError("frozen warmup count HOLD")
    ot,nt=quote_inventory(old_training),quote_inventory(new_training)
    lineage=compare_inventory(ot,nt)
    holds=training_recoveries(old_training,training_holds(old_training),training_holds(new_training),ot,nt)
    cache=source/"warmup-workspace"/"cache"
    before,after=report(old_training,cache),report(new_training,cache)
    transitions=compare_readiness(before,after)
    shutil.copytree(source,destination)
    old_summary=json.loads((source/"warmup-acquire.json").read_text())
    summary=dict(old_summary,readiness=after["counts"],warmup_pairs=after["warmup_pairs"],
                 attempts=0,acquired=0,failure=None,transient_retry_attempts=0,
                 eligible_pending=0,blocked_target_blocks=0)
    # Counters describe this no-fetch rebind, not a new acquisition.
    (destination/"warmup-acquire.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n")
    current=validate_checkpoint(new_training,destination)
    old_files=quote_inventory(source)
    new_files=quote_inventory(destination)
    if old_files!=new_files or digest(source/"warmup-workspace"/"state.json")!=digest(destination/"warmup-workspace"/"state.json"):
        raise ValueError("warmup archive changed HOLD")
    hold_lineage=compare_holds(warmup_holds(source),warmup_holds(destination))
    if current["plan_sha256"]!=prior["plan_sha256"]:
        raise ValueError("plan changed HOLD")
    return dict(status="EXPLORATORY_ONLY",old_training=old,new_training=new,
        old_warmup=prior,new_warmup=current,training_lineage=lineage,training_holds=holds,
        warmup_files_preserved=len(old_files),warmup_holds=hold_lineage,transitions=transitions,
        source_summary_sha256=digest(source/"warmup-acquire.json"),source_summary=old_summary,
        note="No acquisition or plan rewrite. Historical acquisition summary retained in this separate audit; new summary counters describe zero-fetch rebind. No automatic pin promotion or OOS.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("old_training","new_training","source","destination","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--expected-old",type=int,default=88)
    p.add_argument("--expected-new",type=int,default=98)
    p.add_argument("--expected-warmup",type=int,default=20)
    a=p.parse_args()
    r=rebind(a.old_training,a.new_training,a.source,a.destination,a.expected_old,a.expected_new,a.expected_warmup)
    a.output.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("WARMUP_REBIND "+json.dumps(r,allow_nan=False))
