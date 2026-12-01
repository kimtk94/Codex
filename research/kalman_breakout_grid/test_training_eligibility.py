"""Regression tests and compatibility CLI for strict training admission."""
import argparse
import json
import unittest
from pathlib import Path
from baseline import Tick
from training_eligibility import audit, strict_quality, MAX_GAP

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
