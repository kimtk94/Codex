"""Synthetic pre-execution external intent contract. Never accesses prices/provider."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

KEYS=[["EURUSD","2024-06-19T08"],["EURUSD","2024-06-19T09"]]
QUARANTINE=[["XAUUSD","2024-08-20T00"],["XAUUSD","2024-06-19T08"]]

def require(ok, why):
    if not ok:
        raise ValueError(why)

def canonical(value):
    return (json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

def sha(data):
    return hashlib.sha256(data).hexdigest()

def identity():
    return dict(repository=os.environ["GITHUB_REPOSITORY"],run_id=os.environ["GITHUB_RUN_ID"],
                run_attempt=os.environ["GITHUB_RUN_ATTEMPT"],commit=os.environ["GITHUB_SHA"])

def intent():
    return dict(version=1,identity=identity(),keys=KEYS,status="INTENT_UNRESOLVED",
                synthetic_only=True,provider_authorized=False,history_complete=False)

def prepare(root):
    root.mkdir()
    data=canonical(intent())
    (root/"intent.json").write_bytes(data)
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        f.write("intent_sha="+sha(data)+"\n")

def validate(root, expected_sha, expected_identity):
    p=root/"intent.json"
    require(root.is_dir() and not root.is_symlink(),"ROOT_HOLD")
    require(set(x.name for x in root.iterdir())=={"intent.json"} and p.is_file() and not p.is_symlink(),"INVENTORY_HOLD")
    data=p.read_bytes()
    require(sha(data)==expected_sha,"DIGEST_HOLD")
    v=json.loads(data)
    require(v.get("identity")==expected_identity,"IDENTITY_HOLD")
    require(v.get("version")==1 and v.get("status")=="INTENT_UNRESOLVED","STATE_HOLD")
    require(v.get("synthetic_only") is True and v.get("provider_authorized") is False and v.get("history_complete") is False,"OFFLINE_HOLD")
    require(v.get("keys")==KEYS and not any(k in QUARANTINE for k in v["keys"]),"QUEUE_HOLD")
    return v

def reject(fn, reason):
    try: fn()
    except ValueError as exc: require(reason in str(exc),"WRONG_REJECTION")
    else: raise AssertionError("UNEXPECTED_ADMISSION")

def worker(root, expected_sha):
    validate(root,expected_sha,identity())
    # Hard child termination: no worker outcome or artifact upload. External intent already exists.
    result=subprocess.run([sys.executable,"-c","import os; os._exit(73)"],check=False)
    require(result.returncode==73,"SIMULATED_CRASH_NOT_OBSERVED")
    print("EXPECTED_CHILD_EXIT=73; no outcome; no provider calls")

def recover(root, expected_sha):
    v=validate(root,expected_sha,identity())
    checks=["external_intent_restored_and_verified","unresolved_attempt_blocks_replay"]
    # The intent is deliberately unresolved. No completion or retry can be inferred.
    require(v["status"]=="INTENT_UNRESOLVED","UNRESOLVED_HOLD")
    wrong=dict(identity(),run_attempt="different")
    reject(lambda:validate(root,expected_sha,wrong),"IDENTITY")
    checks.append("other_run_attempt_rejected")
    with tempfile.TemporaryDirectory() as td:
        t=Path(td)
        reject(lambda:validate(t,expected_sha,identity()),"INVENTORY")
        checks.append("missing_intent_rejected")
        p=t/"intent.json"
        p.write_bytes(b"{}")
        reject(lambda:validate(t,expected_sha,identity()),"DIGEST")
        checks.append("changed_bytes_rejected")
        changed=dict(v,provider_authorized=True)
        p.write_bytes(canonical(changed))
        reject(lambda:validate(t,sha(p.read_bytes()),identity()),"OFFLINE")
        checks.append("provider_flag_rejected_even_with_matching_digest")
        changed=dict(v,keys=QUARANTINE)
        p.write_bytes(canonical(changed))
        reject(lambda:validate(t,sha(p.read_bytes()),identity()),"QUEUE")
        checks.append("quarantined_queue_rejected")
        p.write_bytes(canonical(v))
        (t/"outcome.json").write_text("{}")
        reject(lambda:validate(t,sha(p.read_bytes()),identity()),"INVENTORY")
        checks.append("untrusted_outcome_rejected")
    require(sha((root/"intent.json").read_bytes())==expected_sha,"RESTORE_MUTATED")
    checks.append("external_intent_unchanged")
    result=dict(status="SYNTHETIC_PASS",checks=checks,count=len(checks),
                intent_sha256=expected_sha,identity=identity(),provider_calls=0,
                capture_authorized=False,history_complete=False,new_ready=0,
                actual_runner_loss_verified=False,cross_run_atomic_reservation_verified=False,
                unresolved_intent=True,automatic_retry=False)
    Path("pre-execution-intent-report.json").write_text(json.dumps(result,indent=2)+"\n")

if __name__=="__main__":
    mode=sys.argv[1]; root=Path(sys.argv[2])
    if mode=="prepare": prepare(root)
    elif mode=="worker": worker(root,sys.argv[3])
    elif mode=="recover": recover(root,sys.argv[3])
    else: raise ValueError("MODE_HOLD")
