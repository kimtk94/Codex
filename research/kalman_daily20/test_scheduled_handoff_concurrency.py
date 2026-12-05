"""Fail-closed workflow provenance and concurrency grouping regression checks.

GitHub Actions allows one running + one pending per concurrency group.
A PR-only research run cannot be allowed to evict a scheduled first seal.
"""
from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/kalman-daily20.yml"
EXPECTED_CRONS = ("40 2 * * 2-6", "40 4 * * 2-6")
PIPELINE_CONTRACT = (
    "research/kalman_daily20/next_session_two_pass_contract.py"
)


class ScheduledHandoffConcurrencyStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = WORKFLOW.read_text(encoding="utf-8")

    def test_pr_research_has_per_pr_group_not_protected_main_group(self):
        value = self.raw
        self.assertIn("github.event_name == 'pull_request'", value)
        self.assertIn("format('pr-{0}', github.event.pull_request.number)", value)
        self.assertIn("|| 'protected-main'", value)
        self.assertNotIn("group: kalman-daily20-research\n", value)

    def test_protected_main_writers_remain_serialized(self):
        value = self.raw
        self.assertIn("group: kalman-daily20-research-", value)
        self.assertIn("cancel-in-progress: false", value)
        self.assertIn("queue: max", value)
        self.assertEqual(value.count("  queue: max"), 1)
        self.assertIn("|| 'protected-main'", value)
        self.assertIn("persist-google-drive:", value)
        expected = "if: github.ref == 'refs/heads/main' && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch')"
        self.assertEqual(value.count(expected), 2)
        for section in ("restore-drive-cache", "persist-google-drive"):
            body = value.split("\n  " + section + ":\n", 1)[1]
            body = re.split(r"\n  [a-z][a-z-]+:\n", body, maxsplit=1)[0]
            self.assertIn("    " + expected, body)
        self.assertNotRegex(value, r"(?m)^  push:$")

    def test_separate_main_contract_review_has_no_protected_jobs(self):
        path = REPO / ".github/workflows/kalman-daily20-main-contract-review.yml"
        raw = path.read_text(encoding="utf-8")
        self.assertIn("name: Kalman Daily20 Main Contract Review (Read Only)", raw)
        self.assertRegex(raw, r"(?m)^  push:$")
        self.assertRegex(raw, r"(?m)^  pull_request:$")
        self.assertIn("branches: [main]", raw)
        self.assertIn("kalman-daily20-main-contract-review.yml", raw)
        self.assertIn("contents: read", raw)
        self.assertIn("group: kalman-daily20-main-contract-review-", raw)
        self.assertIn("cancel-in-progress: false", raw)
        self.assertRegex(raw, r"(?m)^  main-contract-review:$")
        self.assertNotRegex(raw, r"(?m)^  (schedule|workflow_dispatch|workflow_run):")
        for forbidden in ("restore-drive-cache:", "persist-google-drive:", "secrets.", "environment:", "TaehoonServer"):
            self.assertNotIn(forbidden, raw)

    def test_research_requires_matching_event_and_restore_result(self):
        expected = "always() && needs.contracts.result == 'success' && ((github.event_name == 'pull_request' && needs.restore-drive-cache.result == 'skipped') || (github.ref == 'refs/heads/main' && (github.event_name == 'schedule' || github.event_name == 'workflow_dispatch') && needs.restore-drive-cache.result == 'success'))"
        body = self.raw.split("\n  daily-research:\n", 1)[1]
        body = re.split(r"\n  [a-z][a-z-]+:\n", body, maxsplit=1)[0]
        self.assertIn("    if: " + expected, body)
        self.assertIn("if: github.event_name == 'workflow_dispatch' && github.ref != 'refs/heads/main'", self.raw)

    def test_both_exact_original_schedule_slots_are_retained(self):
        raw = self.raw
        for schedule in EXPECTED_CRONS:
            self.assertIn("cron: '" + schedule + "'", raw)
        self.assertEqual(raw.count("cron: '40 "), 2)

    def test_event_name_and_schedule_role_verified_at_both_boundaries(self):
        raw = self.raw
        self.assertEqual(raw.count("python " + PIPELINE_CONTRACT), 2)
        self.assertEqual(raw.count('--event-name "${{ github.event_name }}"'), 2)
        self.assertEqual(raw.count('--schedule-slot "${{ github.event.schedule }}"'), 2)
        self.assertIn('assert r["github_event_origin"]=="${{ github.event_name }}"', raw)
        self.assertIn("r[\"expected_new_bull\"]==r[\"expected_new_bear\"]==0", raw)

    def test_no_auto_live_or_broker_writes_added(self):
        raw = self.raw
        self.assertIn("Kalman Daily 20 Research (No Server / No Live)", raw)
        self.assertIn("source_finality_verified_assets", raw)
        self.assertIn("assert r[\"research_hold\"]", raw)


if __name__ == "__main__":
    unittest.main()
