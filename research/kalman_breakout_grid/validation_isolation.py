"""Inactive XAUUSD Validation-only acquisition contract. Synthetic rehearsal only.

No provider downloader is imported or exposed by CLI. Never use OOS or training
quotes. A future approved real collector needs a separate reviewed activation.
"""
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from backfill_plan import build_plan, canonical_bytes, PILOT_DATES
from backfill_runner import atomic_json, inspect, failure_record
from baseline import load_ticks
from training_eligibility import strict_quality
from warmup_readiness import split_block, timestamp

PLAN_SHA = "8e8954445d4645bdd47342a9d1957a8a8456c86936355602629e5eae85077519"
STATUS = "SYNTHETIC_ONLY_NOT_ADMITTED"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def hours(target):
    t = datetime.strptime(target, "%Y-%m-%dT%H")
    return [(t-timedelta(hours=i)).strftime("%Y-%m-%dT%H") for i in (2,1,0)]

def inventory():
    plan=build_plan()
    require(hashlib.sha256(canonical_bytes(plan)).hexdigest()==PLAN_SHA,"plan drift")
    rows=[r for r in plan["rows"] if r["split"]=="validation" and r["symbol"]=="XAUUSD"]
    eligible={}
    held=[]
    for r in rows:
        target=r["hour_utc"]
        prior=[datetime.strptime(h,"%Y-%m-%dT%H") for h in hours(target)[:2]]
        if any(t.year!=2025 or t.month<2 or t.weekday()>=5 or t.date().isoformat() in PILOT_DATES for t in prior):
            held.append(target)
            continue
        eligible[target]=[dict(r,hour_utc=h,role="TARGET" if h==target else "WARMUP_ONLY") for h in hours(target)]
    unique=[r["hour_utc"] for rs in eligible.values() for r in rs]
    require((len(rows),len(eligible),len(held),len(set(unique)))==(66,61,5,183),"inventory drift")
    require(len(unique)==len(set(unique)) and all(h.startswith("2025-") for h in unique),"split leakage")
    return eligible,held

def rehearse(root, target, fixture):
    """One frozen block, synthetic callback only; new root, never resume/retry."""
    blocks,_=inventory()
    require(target in blocks,"unapproved validation target")
    root=Path(root)
    require(not root.exists() and not root.is_symlink(),"new isolated root required")
    root.mkdir(parents=False)
    ledger=dict(status=STATUS,split="validation",symbol="XAUUSD",target=target,
                plan_sha256=PLAN_SHA,attempts=[],ready=False,live_execution=False,
                automatic_pin_promotion=False,holdout_price_access=False)
    def persist(): atomic_json(root/"ledger.json",ledger)
    persist()
    parts=[]
    for row in blocks[target]:
        h=row["hour_utc"]
        entry=dict(hour_utc=h,role=row["role"],status="ATTEMPT_STARTED")
        ledger["attempts"].append(entry)
        persist()  # before callback, uncertain attempts never silently replay
        stage="fetch"
        try:
            with tempfile.TemporaryDirectory(prefix=".stage-",dir=root) as temp:
                dest=Path(temp)/h
                dest.mkdir()
                path=dest/(h+".csv")
                fixture(row,path)
                stage="validate"
                require({p.name for p in dest.iterdir()}=={path.name,path.with_suffix(".manifest.json").name},"unexpected fixture files")
                require(all(p.is_file() and not p.is_symlink() for p in dest.iterdir()),"invalid fixture entry")
                inspect(path,row)
                ticks=tuple(load_ticks(path))
                qc=strict_quality(ticks,timestamp(h))
                entry["qc"]=qc
                require(qc["eligible"],"strict QC HOLD")
                stage="publish"
                require(not (root/h).exists(),"overwrite blocked")
                dest.rename(root/h)
                parts.append(ticks)
                entry["status"]="SYNTHETIC_QC_PASS"
        except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            entry.update(status="HOLD",failure=failure_record(exc,stage))
            persist()
            return ledger
        persist()
    try:
        history,scored=split_block(parts,target)
        ledger.update(ready=True,history_ticks=len(history),target_ticks=len(scored))
    except ValueError:
        ledger["continuity_hold"]=True
    persist()
    return ledger

if __name__=="__main__":
    blocks,held=inventory()
    print(json.dumps(dict(status=STATUS,planned=66,eligible=len(blocks),calendar_hold=held,
                          unique_quote_hours=183,actual_provider_enabled=False),sort_keys=True))
