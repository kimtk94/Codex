"""Fail-closed validation of a cumulative warmup acquisition checkpoint."""
import argparse
import hashlib
import json
from pathlib import Path
from warmup_plan import build_warmup_plan
from warmup_readiness import report, pair_path
from warmup_runner import validate_hour

def validate_checkpoint(training, bundle):
    bundle = Path(bundle)
    workspace = bundle/"warmup-workspace"
    summary = bundle/"warmup-acquire.json"
    if bundle.is_symlink() or {p.name for p in bundle.iterdir()} != {workspace.name,summary.name}:
        raise ValueError("unexpected checkpoint layout")
    if workspace.is_symlink() or not workspace.is_dir() or summary.is_symlink() or not summary.is_file():
        raise ValueError("invalid checkpoint entry")
    if any(p.is_symlink() or p.name not in {"cache","state.json"} for p in workspace.iterdir()):
        raise ValueError("unexpected workspace entry")
    state_path = workspace/"state.json"
    if not state_path.is_file():
        raise ValueError("missing state")
    plan = build_warmup_plan()
    digest = hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    state = json.loads(state_path.read_text())
    recorded = json.loads(summary.read_text())
    if state.get("plan_sha256") != digest or recorded.get("plan_sha256") != digest or recorded.get("status") != "EXPLORATORY_ONLY":
        raise ValueError("checkpoint plan or status mismatch")
    expected = {(r["symbol"],r["hour_utc"]):r for r in plan["warmup_quotes"]}
    holds = state.get("holds")
    if not isinstance(holds,dict):
        raise ValueError("missing HOLD state")
    for key,value in holds.items():
        if not isinstance(value,dict):
            raise ValueError("invalid HOLD record")
        pair = (value.get("symbol"),value.get("hour_utc"))
        if pair not in expected or key != "|".join(pair) or not isinstance(value.get("reason"),str) or not value["reason"]:
            raise ValueError("invalid HOLD identity")
        if pair_path(workspace/"cache",expected[pair]).parent.exists():
            raise ValueError("conflicting quote and HOLD")
    readiness = report(training,workspace/"cache")
    for row in expected.values():
        path = pair_path(workspace/"cache",row)
        if path.exists():
            validate_hour(path,row)
    if recorded.get("warmup_pairs") != readiness["warmup_pairs"] or recorded.get("readiness") != readiness["counts"] or recorded.get("held") != len(holds):
        raise ValueError("checkpoint accounting mismatch")
    attempts, acquired = recorded.get("attempts"), recorded.get("acquired")
    failure = recorded.get("failure")
    if type(attempts) is not int or type(acquired) is not int or not 0 <= acquired <= attempts <= 2:
        raise ValueError("invalid acquisition accounting")
    if failure is not None:
        if not isinstance(failure,dict) or failure != holds.get(str(failure.get("symbol"))+"|"+str(failure.get("hour_utc"))) or attempts != acquired+1:
            raise ValueError("failure accounting mismatch")
    elif attempts != acquired:
        raise ValueError("attempt accounting mismatch")
    return dict(status="EXPLORATORY_ONLY",warmup_pairs=readiness["warmup_pairs"],held=len(holds),readiness=readiness["counts"],plan_sha256=digest)

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("bundle",type=Path)
    a=p.parse_args()
    print("WARMUP_RESTORE "+json.dumps(validate_checkpoint(a.training,a.bundle),sort_keys=True))
