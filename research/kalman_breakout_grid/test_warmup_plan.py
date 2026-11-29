import hashlib
import unittest
from datetime import datetime, timedelta
from backfill_plan import build_plan, canonical_bytes, PILOT_DATES
from warmup_plan import build_warmup_plan

class WarmupPlanTests(unittest.TestCase):
    def test_frozen_original_unchanged(self):
        before = canonical_bytes(build_plan())
        p = build_warmup_plan()
        self.assertEqual(before, canonical_bytes(build_plan()))
        self.assertEqual(p["original_plan_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(p["original_plan_sha256"], "8e8954445d4645bdd47342a9d1957a8a8456c86936355602629e5eae85077519")

    def test_training_inventory(self):
        p = build_warmup_plan()
        self.assertEqual(len(p["blocks"]), 360)
        self.assertEqual(sum(b["status"] == "HOLD_CALENDAR" for b in p["blocks"]), 35)
        self.assertEqual(len(p["warmup_quotes"]), 650)
        self.assertTrue(all(r["split"] == "train" and r["role"] == "WARMUP_ONLY"
                            for r in p["warmup_quotes"]))
        self.assertEqual(len({(r["symbol"], r["hour_utc"]) for r in p["warmup_quotes"]}), 650)

    def test_causal_contiguous(self):
        p = build_warmup_plan()
        keys = {(r["symbol"], r["hour_utc"]) for r in p["warmup_quotes"]}
        for b in p["blocks"]:
            t = datetime.strptime(b["hour_utc"], "%Y-%m-%dT%H")
            prior = [datetime.strptime(x, "%Y-%m-%dT%H") for x in b["warmup_hours_utc"]]
            self.assertEqual(prior, [t-timedelta(hours=2), t-timedelta(hours=1)])
            if b["status"] == "HOLD_CALENDAR":
                self.assertTrue(b["blocked_hours_utc"])
                self.assertTrue(all((b["symbol"], x) not in keys for x in b["warmup_hours_utc"]))
            else:
                self.assertTrue(all(x.weekday() < 5 and x.year == 2024
                                    and x.date().isoformat() not in PILOT_DATES for x in prior))
                self.assertTrue(all((b["symbol"], x) in keys for x in b["warmup_hours_utc"]))

    def test_deterministic(self):
        self.assertEqual(build_warmup_plan(), build_warmup_plan())

if __name__ == "__main__":
    unittest.main()
