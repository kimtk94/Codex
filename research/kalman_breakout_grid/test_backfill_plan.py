"""Contract checks for frozen candidate hours; no network calls."""
import collections
import unittest
from datetime import datetime
from backfill_plan import build_plan, canonical_bytes, HOURS, SYMBOLS, PILOT_DATES


class BackfillPlanTests(unittest.TestCase):
    def setUp(self):
        self.plan = build_plan()
        self.rows = self.plan["rows"]

    def test_counts_and_unique_keys(self):
        self.assertEqual(len(self.rows), 960)
        self.assertEqual(len({(r["symbol"], r["hour_utc"]) for r in self.rows}), 960)
        self.assertEqual(collections.Counter(r["split"] for r in self.rows),
                         {"train": 360, "validation": 330, "oos": 270})

    def test_split_boundaries_and_pilot_exclusion(self):
        years = {"train": 2024, "validation": 2025, "oos": 2026}
        for r in self.rows:
            day = datetime.fromisoformat(r["hour_utc"])
            self.assertEqual(day.year, years[r["split"]])
            self.assertLess(day.weekday(), 5)
            self.assertNotIn(day.date().isoformat(), PILOT_DATES)
            if r["split"] != "train":
                self.assertGreater(day.month, 1)
            if r["split"] == "oos":
                self.assertLessEqual(day.month, 10)

    def test_matched_hours_and_instrument_separation(self):
        by_hour = collections.defaultdict(set)
        by_month = collections.defaultdict(set)
        for r in self.rows:
            ts = datetime.fromisoformat(r["hour_utc"])
            by_hour[r["hour_utc"]].add(r["symbol"])
            by_month[(ts.year, ts.month)].add(ts.date())
            self.assertIn(ts.hour, HOURS)
            self.assertEqual(r["instrument_class"], SYMBOLS[r["symbol"]])
            self.assertEqual(r["status"], "PLANNED_UNVERIFIED")
        self.assertEqual(len(by_hour), 192)
        self.assertTrue(all(s == set(SYMBOLS) for s in by_hour.values()))
        self.assertEqual(len(by_month), 32)
        self.assertTrue(all(len(d) == 2 and {x.day <= 15 for x in d} == {True, False}
                            for d in by_month.values()))

    def test_repeatable_bytes_and_missing_policy(self):
        self.assertEqual(canonical_bytes(self.plan), canonical_bytes(build_plan()))
        self.assertIn("HOLD", self.plan["missing_policy"])
        self.assertIn("no replacement", self.plan["missing_policy"])
        self.assertIn("retrospective", self.plan["oos_policy"])


if __name__ == "__main__":
    unittest.main()
