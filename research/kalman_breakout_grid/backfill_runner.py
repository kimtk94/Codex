"""Bounded, resumable training-only quote backfill. Research, never orders."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from backfill_plan import build_plan, canonical_bytes
from download_hour import SCALE
from replay_archives import validate

HERE = Path(__file__).resolve().parent
MAX_BATCH = 20


def inspect(path, row):
    m = json.loads(path.with_suffix(".manifest.json").read_text())
    dt = datetime.strptime(row["hour_utc"], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    symbol = row["symbol"]
    source = (f"https://datafeed.dukascopy.com/datafeed/{symbol}/"
              f"{dt.year:04d}/{dt.month-1:02d}/{dt.day:02d}/{dt.hour:02d}h_ticks.bi5")
    expected = dict(symbol=symbol, hour=dt.isoformat(), source=source,
                    scale=SCALE[symbol], instrument_class=row["instrument_class"],
                    status="PILOT_UNCERTIFIED")
    if any(m.get(k) != v for k, v in expected.items()):
        raise ValueError("manifest provenance mismatch")
    if not re.fullmatch(r"[0-9a-f]{64}", str(m.get("raw_sha256"))):
        raise ValueError("missing raw digest")
    return len(validate(path, symbol))


def fetch(row, path):
    subprocess.run([sys.executable, str(HERE / "download_hour.py"),
                    row["symbol"], row["hour_utc"], str(path)],
                   check=True, timeout=180, stderr=subprocess.PIPE, text=True)


def failure_record(exc, stage):
    """Allowlisted diagnostics only; no raw stderr, URLs or local paths."""
    code = None
    if stage == "validate":
        category = "DATA_VALIDATION"
    elif stage == "publish":
        category = "PUBLISH_FAILURE"
    elif isinstance(exc, (subprocess.TimeoutExpired, TimeoutError)):
        category = "TIMEOUT"
    elif isinstance(exc, subprocess.CalledProcessError):
        lines = (exc.stderr or "").strip().splitlines() if isinstance(exc.stderr, str) else []
        last = lines[-1] if lines else ""
        match = re.fullmatch(r"urllib\.error\.HTTPError: HTTP Error ([1-5][0-9]{2})(?::.*)?", last)
        if match:
            code = int(match.group(1))
            category = ("HTTP_TRANSIENT" if code in (408, 429, 500, 502, 503, 504)
                        else "HTTP_NOT_FOUND" if code in (404, 410) else "HTTP_OTHER")
        elif re.fullmatch(r"(?:urllib\.error\.URLError: <urlopen error )?.*(?:Connection reset by peer|\[Errno 104\]).*", last) or last.startswith("ConnectionResetError:"):
            category = "CONNECTION_RESET"
        elif last.startswith("TimeoutError:") or (last.startswith("urllib.error.URLError:") and "timed out" in last.lower()):
            category = "TIMEOUT"
        elif last.startswith(("ValueError:", "_lzma.LZMAError:", "lzma.LZMAError:")):
            category = "SOURCE_DATA_INVALID"
        elif last.startswith("urllib.error.URLError:"):
            category = "NETWORK_OTHER"
        else:
            category = "SUBPROCESS_UNKNOWN"
    elif isinstance(exc, ConnectionResetError):
        category = "CONNECTION_RESET"
    else:
        category = "FETCH_UNKNOWN"
    return dict(schema_version=1, stage=stage, category=category,
                http_status=code, retry_candidate=category in
                ("HTTP_TRANSIENT", "CONNECTION_RESET", "TIMEOUT", "NETWORK_OTHER"))


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                     dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, sort_keys=True, allow_nan=False)
            f.write("\n")
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def run(root, limit=5, retry_hold=False, downloader=fetch):
    if type(limit) is not int or not 1 <= limit <= MAX_BATCH:
        raise ValueError("limit must be 1..20")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".backfill-lock"
    lock.mkdir()  # fail closed on concurrent or interrupted writer
    try:
        return run_locked(root, limit, retry_hold, downloader)
    finally:
        lock.rmdir()


def run_locked(root, limit, retry_hold, downloader):
    plan = build_plan()
    digest = hashlib.sha256(canonical_bytes(plan)).hexdigest()
    seal = root / "plan.json"
    if seal.exists():
        if json.loads(seal.read_text()) != plan:
            raise ValueError("frozen plan mismatch")
    else:
        atomic_json(seal, plan)
    rows = []
    attempts = 0
    for row in plan["rows"]:
        if row["split"] != "train":
            continue  # no validation/OOS quote acquisition through this runner
        parent = root / "train" / row["symbol"]
        hour = row["hour_utc"]
        final = parent / hour
        csv = final / (hour + ".csv")
        hold = parent / (hour + ".hold.json")
        result = dict(row, status="PENDING")
        if final.exists():
            try:
                result.update(status="REUSED_UNCERTIFIED", rows=inspect(csv, row))
            except (ValueError, OSError, KeyError, TypeError) as exc:
                result.update(status="HOLD_CORRUPT", error=str(exc))
        elif hold.exists() and not retry_hold:
            result.update(status="HOLD_PRIOR_FAILURE")
        elif attempts < limit:
            attempts += 1
            parent.mkdir(parents=True, exist_ok=True)
            stage_name = "fetch"
            try:
                with tempfile.TemporaryDirectory(prefix=".stage-", dir=parent) as stage:
                    staged = Path(stage) / hour
                    staged.mkdir()
                    path = staged / csv.name
                    downloader(row, path)
                    stage_name = "validate"
                    count = inspect(path, row)
                    stage_name = "publish"
                    # Publish validated CSV and manifest together; never overwrite.
                    staged.rename(final)
                hold.unlink(missing_ok=True)
                result.update(status="FETCHED_UNCERTIFIED", rows=count)
            except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                failure = failure_record(exc, stage_name)
                result.update(status="HOLD_FETCH", error=failure["category"], failure=failure)
                print("BACKFILL_FAILURE " + json.dumps(dict(symbol=row["symbol"], hour_utc=hour, **failure), sort_keys=True), flush=True)
                atomic_json(hold, result)
        rows.append(result)
    counts = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    report = dict(plan_sha256=digest, split="train", attempts=attempts,
                  status="EXPLORATORY_ONLY", counts=counts, rows=rows)
    atomic_json(root / "training_status.json", report)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--retry-hold", action="store_true")
    a = p.parse_args()
    report = run(a.root, a.limit, a.retry_hold)
    print("BACKFILL_STATUS " + json.dumps({k: v for k, v in report.items()
                                          if k != "rows"}, sort_keys=True))
    if report["counts"].get("HOLD_FETCH", 0) or report["counts"].get("HOLD_CORRUPT", 0):
        raise SystemExit("backfill HOLD; inspect status")
