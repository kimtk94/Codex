"""Read-only strict training admission audit and CI regression tests.

Archive reuse is not analysis eligibility. Never changes source files or
legacy coverage counts. Run as a CLI with an extracted training archive.
"""
import argparse
import json
import math
import unittest
from datetime import datetime, timezone
from pathlib import Path

from baseline import Tick, load_ticks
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

class StrictTrainingEligibilityTests(unittest.TestCase):
    def setUp(self):
        self.t = [Tick(i*60+5,1.,1.001) for i in range(60)]
    def test_complete(self):
        self.assertTrue(strict_quality(self.t,0)["eligible"])
    def test_59_minutes_under_gap_limit(self):
        # Remove minute 8; keep a late quote in minute 7 to make the gap <120s.
        t = self.t[:8]+[Tick(475,1.,1.001)]+self.t[9:]
        r = strict_quality(t,0)
        self.assertEqual(r["missing_minutes"],[8])
        self.assertLess(r["max_gap_seconds"],120)
        self.assertFalse(r["eligible"])
    def test_duplicate(self):
        self.assertIn("NONINCREASING_TIMESTAMP",strict_quality(self.t[:4]+[self.t[3]]+self.t[4:],0)["reasons"])
    def test_crossed(self):
        self.assertIn("INVALID_QUOTE",strict_quality([Tick(5,2.,1.)]+self.t[1:],0)["reasons"])
    def test_outside(self):
        self.assertIn("OUTSIDE_HOUR",strict_quality([Tick(-1,1.,1.)]+self.t,0)["reasons"])
    def test_gap(self):
        self.assertIn("GAP_GT_120S",strict_quality(self.t[3:],0)["reasons"])
    def test_nonfinite_timestamp(self):
        self.assertFalse(strict_quality([Tick(float("nan"),1.,1.)],0)["eligible"])
    def test_nonfinite_price(self):
        self.assertFalse(strict_quality([Tick(5,float("inf"),1.)]+self.t[1:],0)["eligible"])
    def test_empty(self):
        self.assertFalse(strict_quality([],0)["eligible"])

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("output",type=Path)
    a = p.parse_args()
    if a.output.resolve().is_relative_to(a.training.resolve()):
        p.error("output must be outside the immutable input archive")
    result = audit(a.training)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,allow_nan=False,indent=2)
        f.write("\n")
    print("STRICT_TRAINING_AUDIT "+json.dumps({k:v for k,v in result.items() if k!="rows"}))
