"""Read-only strict training admission audit.

Archive reuse is not analysis eligibility. Never changes source files or
legacy coverage counts. Used for read-only acquisition admission.
"""
import math
from datetime import datetime, timezone
from pathlib import Path

from baseline import load_ticks
from backfill_resume import validate_restore
from backfill_plan import build_plan

MAX_GAP = 120.0

def strict_quality(ticks, start):
    ticks = tuple(ticks)
    if not ticks:
        return dict(eligible=False, reasons=["EMPTY"], minute_coverage=0,
                    missing_minutes=list(range(60)), max_gap_seconds=None)
    reasons = []
    times = [t.ts for t in ticks]
    if any(not math.isfinite(x) for x in times):
        return dict(eligible=False, reasons=["NONFINITE_TIMESTAMP"],
                    minute_coverage=None, missing_minutes=None, max_gap_seconds=None)
    if any(not start <= x < start + 3600 for x in times):
        reasons.append("OUTSIDE_HOUR")
    gaps = [b-a for a,b in zip(times,times[1:])]
    if any(g <= 0 for g in gaps):
        reasons.append("NONINCREASING_TIMESTAMP")
    if any(not math.isfinite(t.bid) or not math.isfinite(t.ask)
           or not 0 < t.bid <= t.ask for t in ticks):
        reasons.append("INVALID_QUOTE")
    minutes = {int((x-start)//60) for x in times if start <= x < start+3600}
    missing = sorted(set(range(60))-minutes)
    if missing:
        reasons.append("MISSING_MINUTE")
    gap = max([times[0]-start, start+3600-times[-1], *gaps])
    if gap > MAX_GAP:
        reasons.append("GAP_GT_120S")
    return dict(eligible=not reasons, reasons=reasons, minute_coverage=len(minutes),
                missing_minutes=missing, max_gap_seconds=gap)

def audit(root):
    root = Path(root)
    restored = validate_restore(root)
    rows = []
    for row in build_plan()["rows"]:
        if row["split"] != "train":
            continue
        s,h = row["symbol"],row["hour_utc"]
        p = root/"train"/s/h/(h+".csv")
        if not p.exists():
            continue
        start = datetime.strptime(h,"%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp()
        rows.append(dict(symbol=s, hour_utc=h, **strict_quality(load_ticks(p),start)))
    if len(rows) != restored["reusable_uncertified"]:
        raise ValueError("strict audit inventory mismatch")
    return dict(status="TRAINING_DIAGNOSTIC_ONLY", archive_restore=restored,
                strict_eligible=sum(r["eligible"] for r in rows),
                strict_hold=sum(not r["eligible"] for r in rows), rows=rows,
                note="No modification, acquisition, certification, strategy freeze or OOS access.")
