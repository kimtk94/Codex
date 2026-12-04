"""Synthetic cross-runner journal handoff: no market data or provider access."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from offline_attempt_journal_contract import execute_fixture, QUEUE

def require(ok, why):
    if not ok:
        raise ValueError(why)

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def manifest(root):
    entries = {}
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), "SYMLINK_HOLD")
        if p.is_file() and p != root/"manifest.json":
            entries[p.relative_to(root).as_posix()] = sha(p)
        else:
            require(p.is_dir() or p == root/"manifest.json", "TYPE_HOLD")
    return entries

def produce(root):
    root.mkdir()
    for mode, kwargs in [
        ("audit-failure", {"fail_audit":True}),
        ("unresolved-intent", {"crash_after_intent":True}),
        ("partial-failure", {"outcomes":("SUCCESS","FAILURE")}),
    ]:
        try:
            execute_fixture(root/mode, QUEUE, history_complete=True, authorized=True,
                            **({"outcomes":("SUCCESS","SUCCESS")} | kwargs))
        except RuntimeError as exc:
            require(str(exc).startswith(("SIMULATED_", "SYNTHETIC_")), "UNEXPECTED_FAILURE")
        else:
            raise ValueError("EXPECTED_SYNTHETIC_FAILURE_MISSING")
    payload = {"version":1,"synthetic_only":True,"files":manifest(root)}
    (root/"manifest.json").write_text(json.dumps(payload,sort_keys=True)+"\n")
    with open(os.environ["GITHUB_OUTPUT"],"a") as f:
        f.write("manifest_sha="+sha(root/"manifest.json")+"\n")

def verify(root, expected):
    require(root.is_dir() and not root.is_symlink(), "ROOT_HOLD")
    p=root/"manifest.json"
    require(p.is_file() and not p.is_symlink(), "MANIFEST_HOLD")
    require(sha(p)==expected,"MANIFEST_DIGEST_HOLD")
    m=json.loads(p.read_text())
    require(m["version"]==1 and m["synthetic_only"] is True,"SCHEMA_HOLD")
    require(m["files"]==manifest(root),"INVENTORY_OR_DIGEST_HOLD")
    return len(m["files"])

def reject(call, expected):
    try:
        call()
    except ValueError as exc:
        require(expected in str(exc),"WRONG_REJECTION")
    else:
        raise AssertionError("UNEXPECTED_ADMISSION")

def consume(root, expected):
    count=verify(root,expected)
    checks=["restored_manifest_and_file_hashes"]
    for mode, reason in [
        ("audit-failure","PRIOR"), ("unresolved-intent","UNRESOLVED"),
        ("partial-failure","PRIOR"),
    ]:
        reject(lambda: execute_fixture(root/mode, QUEUE, outcomes=("SUCCESS","SUCCESS"),
                history_complete=True, authorized=True),reason)
        checks.append(mode+"_replay_blocked")
    require(verify(root,expected)==count,"RESTORE_MUTATED")
    checks.append("restored_bytes_unchanged")
    with tempfile.TemporaryDirectory() as t:
        t=Path(t)
        for mode in ("missing","tampered","unexpected","manifest","symlink"):
            copy=t/mode
            shutil.copytree(root,copy)
            p=next(copy.glob("*/**/intent.json"))
            if mode=="missing": p.unlink()
            elif mode=="tampered": p.write_text("{}")
            elif mode=="unexpected": (copy/"unexpected.json").write_text("{}")
            elif mode=="manifest": (copy/"manifest.json").write_text("{}")
            elif mode=="symlink": p.unlink(); p.symlink_to(copy/"manifest.json")
            reject(lambda:verify(copy,expected), {"manifest":"MANIFEST_DIGEST","symlink":"SYMLINK"}.get(mode,"INVENTORY"))
            checks.append(mode+"_rejected")
    return {"status":"SYNTHETIC_PASS","checks":checks,"count":len(checks),
            "restored_files":count,"manifest_sha256":expected,"provider_calls":0,
            "capture_authorized":False,"history_complete":False,"new_ready":0,
            "runner_loss_before_upload_verified":False,"oos_access":False}

if __name__=="__main__":
    mode,root=sys.argv[1:3]
    if mode=="produce": produce(Path(root))
    elif mode=="consume":
        result=consume(Path(root),sys.argv[3])
        Path("cross-runner-report.json").write_text(json.dumps(result,indent=2)+"\n")
    else: raise ValueError("mode")
