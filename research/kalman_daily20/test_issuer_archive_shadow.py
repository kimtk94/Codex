import unittest
from issuer_archive_shadow import settlement_inventory

class ShadowSettlementTests(unittest.TestCase):
    def fixture(self):
        return dict(research_only=True, production_writes=False, strategy_promoted=False, live_execution=False,
                    actual_forward_outcomes_approved_for_attribution=False, source_digests={"x":"a"},
                    original_journals_unchanged=True, signal_count=240, pending_unmatured=240, settled_events=0,
                    observations=[dict(original_signal_hash=str(i),state="PENDING_UNMATURED_4_XNYS_SESSIONS",
                                       original_settlement_hash=None, exit_date="2026-11-27" if i<60 else "2026-11-30")
                                  for i in range(240)])

    def test_due_not_settled(self):
        r=settlement_inventory(self.fixture(),{"x":"a"},"2026-11-27")
        self.assertEqual(r["due_by_failed_session"],60)
        self.assertEqual(r["settled_by_this_audit"],0)
        self.assertEqual(r["current_settlement_state"],"UNVERIFIED")

    def test_lineage_and_duplicate_rejected(self):
        with self.assertRaisesRegex(ValueError,"lineage HOLD"):
            settlement_inventory(self.fixture(),{"x":"b"},"2026-11-27")
        r=self.fixture()
        r["observations"][1]["original_signal_hash"]="0"
        with self.assertRaisesRegex(ValueError,"state HOLD"):
            settlement_inventory(r,{"x":"a"},"2026-11-27")

    def test_promotion_rejected(self):
        r=self.fixture()
        r["strategy_promoted"]=True
        with self.assertRaisesRegex(ValueError,"governance HOLD"):
            settlement_inventory(r,{"x":"a"},"2026-11-27")
