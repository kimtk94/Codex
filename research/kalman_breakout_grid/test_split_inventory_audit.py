import copy
import unittest
from backfill_plan import build_plan
from split_inventory_audit import audit, PLAN_SHA256


class SplitInventoryAuditTests(unittest.TestCase):
    def test_frozen_inventory_and_embargo(self):
        report = audit(build_plan())
        self.assertEqual(report["plan_sha256"], PLAN_SHA256)
        self.assertEqual(report["cross_split_overlap"], 0)
        for split, targets, eligible, warmup in (
            ("train", 360, 325, 650),
            ("validation", 330, 305, 610),
            ("oos", 270, 240, 480),
        ):
            row = report["splits"][split]
            self.assertEqual(row["planned_targets"], targets)
            self.assertEqual(row["calendar_eligible"], eligible)
            self.assertEqual(row["unique_warmup_hours"], warmup)
        for field in ("quote_access", "holdout_opened", "strategy_frozen", "oos_authorized"):
            self.assertIs(report[field], False)

    def test_mutated_plan_rejected(self):
        for field, value in (("hour_utc", "2025-01-02T01"),
                             ("split", "oos"), ("symbol", "UNKNOWN")):
            with self.subTest(field=field):
                plan = copy.deepcopy(build_plan())
                plan["rows"][0][field] = value
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    audit(plan)

    def test_missing_or_reordered_target_rejected(self):
        for change in ("delete", "reverse"):
            plan = build_plan()
            if change == "delete":
                plan["rows"].pop()
            else:
                plan["rows"].reverse()
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                audit(plan)
