"""Bounded research-only warmup fetch, prioritizing existing target hours."""
import argparse
import hashlib
import json
import math
import subprocess
import tempfile
from pathlib import Path
from backfill_runner import (atomic_json, fetch, inspect, failure_record,
                             MAX_TRANSIENT_RETRIES, TRANSIENT_HTTP)
from baseline import load_ticks
from training_eligibility import audit as audit_training
from quote_quality import metrics
from warmup_plan import build_warmup_plan
from warmup_readiness import report, pair_path, timestamp, MAX_GAP_SECONDS

MAX_BATCH = 2

class WarmupCoverageError(ValueError):
    def __init__(self, quality):
        super().__init__("warmup coverage HOLD")
        self.quality = quality

def validate_hour(path, row):
    count = inspect(path, row)
    ticks = tuple(load_ticks(path))
    if any(not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask))
           or not 0 < t.bid <= t.ask for t in ticks):
        raise ValueError("invalid quote")
    m = metrics(ticks,timestamp(row["hour_utc"]))
    if m["minute_coverage"] != 60 or m["max_gap_including_edges_seconds"] > MAX_GAP_SECONDS:
        raise WarmupCoverageError(dict(
            ticks=m["ticks"], minute_coverage=m["minute_coverage"],
            required_minutes=60, max_gap_including_edges_seconds=m["max_gap_including_edges_seconds"],
            max_allowed_gap_seconds=MAX_GAP_SECONDS,
            incomplete_minutes=m["minute_coverage"] != 60,
            excessive_gap=m["max_gap_including_edges_seconds"] > MAX_GAP_SECONDS))
    return count

def warmup_retry_count(record, key):
    """Accept only identity-matched, structured transient fetch HOLDs."""
    if not isinstance(record, dict) or (record.get("symbol"), record.get("hour_utc")) != key:
        return None
    f = record.get("failure")
    if not isinstance(f, dict) or type(f.get("schema_version")) is not int or f["schema_version"] != 1:
        return None
    if f.get("stage") != "fetch" or f.get("retry_candidate") is not True:
        return None
    category, code = f.get("category"), f.get("http_status")
    if record.get("reason") != category:
        return None
    if category == "HTTP_TRANSIENT":
        if type(code) is not int or code not in TRANSIENT_HTTP:
            return None
    elif category not in ("TIMEOUT", "CONNECTION_RESET") or code is not None:
        return None
    retries = record.get("transient_retries", 0)
    return retries if type(retries) is int and 0 <= retries < MAX_TRANSIENT_RETRIES else None

def run(training, workspace, limit=2, downloader=fetch, retry_transient=False):
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH:
        raise ValueError("limit must be 1..2")
    training, workspace = Path(training), Path(workspace)
    a,b = training.resolve(),workspace.resolve()
    if a == b or a in b.parents or b in a.parents or workspace.is_symlink():
        raise ValueError("separate workspace required")
    cache = workspace/"cache"
    initial = report(training,cache)
    strict = audit_training(training)
    admission = {(r["symbol"], r["hour_utc"]): r for r in strict["rows"]}
    if len(admission) != len(strict["rows"]):
        raise ValueError("strict target inventory HOLD")
    plan = build_warmup_plan()
    expected = {(r["symbol"],r["hour_utc"]):r for r in plan["warmup_quotes"]}
    digest = hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    workspace.mkdir(parents=True,exist_ok=True)
    lock = workspace/".lock"
    lock.mkdir()
    try:
        state_path = workspace/"state.json"
        if state_path.is_symlink():
            raise ValueError("symlink state")
        state = json.loads(state_path.read_text()) if state_path.exists() else dict(plan_sha256=digest,holds={})
        if state.get("plan_sha256") != digest or not isinstance(state.get("holds"),dict):
            raise ValueError("warmup state mismatch")
        if any(k not in {s+"|"+h for s,h in expected} for k in state["holds"]):
            raise ValueError("unexpected HOLD key")
        # Validate all existing files before any network I/O.
        for key,row in expected.items():
            path = pair_path(cache,row)
            if path.exists():
                validate_hour(path,row)
                if "|".join(key) in state["holds"]:
                    raise ValueError("conflicting cached and HOLD state")
        queue = []
        blocked_target_blocks = 0
        viable = []
        excluded = []
        for b in initial["rows"]:
            if b.get("target_present") and b["status"] == "HOLD_MISSING":
                key = (b["symbol"], b["hour_utc"])
                if key not in admission:
                    raise ValueError("strict target identity HOLD")
                if not admission[key]["eligible"]:
                    excluded.append(admission[key])
                    continue
                missing = [(b["symbol"], h) for h in b["missing_warmup_hours"]]
                held = [key for key in missing if "|".join(key) in state["holds"]]
                retry_key = None
                if held:
                    if (retry_transient and len(held) == 1
                            and warmup_retry_count(state["holds"]["|".join(held[0])], held[0]) is not None):
                        retry_key = held[0]
                    else:
                        blocked_target_blocks += 1
                        continue
                viable.append((missing, retry_key, b["hour_utc"][:10]))
        print("WARMUP_TARGET_QC " + json.dumps(dict(strict_eligible=strict["strict_eligible"],
              strict_hold=strict["strict_hold"], excluded_pending=excluded), sort_keys=True, allow_nan=False))
        # Prioritize unrepresented target dates, then lower acquisition cost.
        # Quote-blind: no returns or signal outcomes enter this ordering.
        ready_dates = {}
        for b in initial["rows"]:
            if b["status"] == "READY_UNCERTIFIED" and admission.get((b["symbol"], b["hour_utc"]), {}).get("eligible"):
                day = b["hour_utc"][:10]
                ready_dates[day] = ready_dates.get(day, 0) + 1
        selected_retry = None
        for missing, retry_key, day in sorted(viable, key=lambda v: (
                len(v[0]) > limit, ready_dates.get(v[2], 0),
                len(v[0]), v[1] is None, v[2])):
            if retry_key is not None:
                if selected_retry is not None and retry_key != selected_retry:
                    continue
                if len(queue) + len([key for key in missing if key not in queue]) > limit:
                    continue
                selected_retry = retry_key
                missing = [retry_key] + [key for key in missing if key != retry_key]
            for key in missing:
                if key not in queue:
                    queue.append(key)
        attempts, acquired, failure = 0,0,None
        transient_attempts = 0
        atomic_json(state_path,state)
        for key in queue[:limit]:
            row = expected[key]
            path = pair_path(cache,row)
            path.parent.parent.mkdir(parents=True,exist_ok=True)
            attempts += 1
            stage_name = "fetch"
            hold_key = "|".join(key)
            retry_count = None
            if key == selected_retry:
                retry_count = warmup_retry_count(state["holds"][hold_key], key) + 1
                transient_attempts += 1
                state["holds"][hold_key]["transient_retries"] = retry_count
                atomic_json(state_path,state)
            try:
                with tempfile.TemporaryDirectory(prefix=".stage-",dir=workspace) as tmp:
                    staged = Path(tmp)/path.parent.name
                    staged.mkdir()
                    f = staged/path.name
                    downloader(row,f)
                    stage_name = "validate"
                    if {p.name for p in staged.iterdir()} != {f.name,f.with_suffix(".manifest.json").name} or any(p.is_symlink() or not p.is_file() for p in staged.iterdir()):
                        raise ValueError("unexpected staged files")
                    validate_hour(f,row)
                    stage_name = "publish"
                    if path.parent.exists():
                        raise ValueError("refuse overwrite")
                    staged.rename(path.parent)
                if retry_count is not None:
                    del state["holds"][hold_key]
                    atomic_json(state_path,state)
                acquired += 1
            except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
                diagnostic = failure_record(exc, stage_name)
                failure = dict(symbol=key[0],hour_utc=key[1],reason=diagnostic["category"],
                               failure=diagnostic)
                if retry_count is not None:
                    failure["transient_retries"] = retry_count
                if isinstance(exc, WarmupCoverageError):
                    failure["reason"] = "warmup coverage HOLD"
                    failure["quality"] = exc.quality
                print("WARMUP_FAILURE " + json.dumps(failure,sort_keys=True,allow_nan=False),flush=True)
                state["holds"]["|".join(key)] = failure
                atomic_json(state_path,state)
                break  # stop the batch on first failure; never retry storm
        after = report(training,cache)
        return dict(status="EXPLORATORY_ONLY",attempts=attempts,acquired=acquired,
                    failure=failure,held=len(state["holds"]),eligible_pending=len(queue),
                    blocked_target_blocks=blocked_target_blocks, transient_retry_attempts=transient_attempts,
                    readiness=after["counts"],warmup_pairs=after["warmup_pairs"],
                    plan_sha256=digest)
    finally:
        lock.rmdir()

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("workspace",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--limit",type=int,default=2)
    p.add_argument("--retry-transient",action="store_true")
    a = p.parse_args()
    result = run(a.training,a.workspace,a.limit,retry_transient=a.retry_transient)
    atomic_json(a.out,result)
    print("WARMUP_ACQUIRE "+json.dumps(result,sort_keys=True))
    if result["failure"]:
        raise SystemExit("warmup acquisition HOLD")
