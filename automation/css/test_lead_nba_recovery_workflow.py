"""Offline contract for the opt-in recovery lane; no network or writer imports."""
from pathlib import Path
import re
import unittest

WORKFLOW = Path(__file__).resolve().parents[2] / ".github/workflows/lead-unsent-gap-refresh.yml"
TEXT = WORKFLOW.read_text(encoding="utf-8")
AUDIT = TEXT.split("  audit-and-review:\n", 1)[1]
MANUAL = "github.event_name == 'workflow_dispatch' && inputs.apply_nba_recovery == true && inputs.apply_snapshot == true && github.ref == 'refs/heads/main'"

def step(name):
    marker = "      - name: " + name + "\n"
    if AUDIT.count(marker) != 1:
        raise AssertionError("nonunique step: " + name)
    return AUDIT.split(marker, 1)[1].split("\n      - ", 1)[0]

class RecoveryContract(unittest.TestCase):
    def test_recovery_is_explicit_and_default_off(self):
        self.assertRegex(TEXT, r"(?m)^      apply_nba_recovery:\n        description: [^\n]+\n        type: boolean\n        default: false$")
        gate = step("Validate explicit independent NBA recovery request")
        self.assertIn("inputs.apply_nba_recovery == true", gate)
        self.assertIn("RECOVERY_MAIN: ${{ github.ref == 'refs/heads/main' }}", gate)
        self.assertIn("RECOVERY_SNAPSHOT: ${{ inputs.apply_snapshot == true }}", gate)
        self.assertIn('os.environ.get("RECOVERY_MAIN") == "true" and (os.environ.get("RECOVERY_REQUESTED") != "true" or os.environ.get("RECOVERY_SNAPSHOT") == "true")', gate)
        self.assertIn("NBA_RECOVERY_REQUEST_HOLD", gate)

    def test_manual_snapshot_only_is_main_bound_before_checkout(self):
        gate=step("Validate explicit independent NBA recovery request")
        self.assertIn("inputs.apply_snapshot == true || inputs.apply_nba_recovery == true",gate)
        self.assertIn("RECOVERY_REQUESTED: ${{ inputs.apply_nba_recovery == true }}",gate)
        self.assertLess(AUDIT.index("Validate explicit independent NBA recovery request"),AUDIT.index("actions/checkout@v4"))
        self.assertIn("(github.event_name == 'workflow_dispatch' && inputs.apply_snapshot == true && github.ref == 'refs/heads/main')", AUDIT)

    def test_current_source_guard_precedes_all_recovery_writers(self):
        order = [
            "Validate explicit independent NBA recovery request",
            "Verify current SFDC report slot before independent recovery (read only)",
            "Refresh personal-only sent evidence (no CRM or email writes)",
            "Refresh verified QQ reply evidence after verified Report or explicit recovery",
            "Refresh NBA Pool from just-verified personal sent evidence",
            "Append stable checkbox identities after NBA readback",
        ]
        positions = [AUDIT.index("      - name: " + n + "\n") for n in order]
        self.assertEqual(positions, sorted(set(positions)))
        source = step(order[1])
        self.assertIn("inputs.apply_nba_recovery == true", source)
        self.assertIn("run: python automation/sfdc/source_freshness_guard.py", source)
        for name in order:
            block = step(name)
            self.assertNotIn("continue-on-error", block)
            self.assertNotIn("always()", block)
            self.assertNotIn("failure()", block)

    def test_all_nba_writers_share_explicit_gate(self):
        for name, flag in [
            ("Refresh verified QQ reply evidence after verified Report or explicit recovery", "NBA_REPLY_DASHBOARD_WRITE: 'true'"),
            ("Refresh NBA Pool from just-verified personal sent evidence", "NBA_DRY_RUN: 'false'"),
            ("Append stable checkbox identities after NBA readback", "NBA_DRY_RUN: 'false'"),
        ]:
            block = step(name)
            self.assertIn("if: ${{ github.event_name == 'workflow_run' || (" + MANUAL + ") }}", block)
            self.assertIn(flag, block)

    def test_automatic_upstream_failure_stays_blocked(self):
        gate = AUDIT.split("    runs-on:", 1)[0]
        self.assertIn("github.event.workflow_run.conclusion == 'success'", gate)
        self.assertIn("github.event.workflow_run.head_branch == 'main'", gate)
        self.assertNotIn("conclusion == 'failure'", gate)
        self.assertNotIn("continue-on-error", AUDIT)

    def test_preview_and_all_apply_paths_are_mutually_exclusive(self):
        gate = AUDIT.split("    runs-on:", 1)[0]
        self.assertIn("!(github.event_name == 'workflow_dispatch' && inputs.preview_views)", gate)
        preview = TEXT.split("  preview-views:\n", 1)[1]
        self.assertIn("github.event_name == 'workflow_dispatch' && inputs.preview_views == true", preview)
        self.assertIn("APPLY_REQUESTED: ${{ inputs.apply_snapshot }}", preview)
        self.assertIn("NBA_RECOVERY_REQUESTED: ${{ inputs.apply_nba_recovery }}", preview)
        self.assertIn('run: test "$APPLY_REQUESTED" = false && test "$NBA_RECOVERY_REQUESTED" = false', preview)
        self.assertLess(preview.index("Reject simultaneous apply request"), preview.index("actions/checkout"))
        self.assertLess(preview.index("Reject simultaneous apply request"), preview.index("Preview derived views"))
        self.assertNotIn("NBA_DRY_RUN: 'false'", preview)
        self.assertNotIn("LEAD_PERSONAL_APPLY:", preview)

    def test_pr_queue_is_isolated_but_live_queue_serialized(self):
        self.assertIn("group: ${{ github.event_name == 'pull_request' && format('personal-lead-sent-qq-review-pr-{0}', github.event.pull_request.number) || 'personal-lead-sent-qq-review' }}", TEXT)
        self.assertIn("cancel-in-progress: false", TEXT)
        self.assertIn("if: github.event_name == 'pull_request'", TEXT.split("  offline-pr-test:",1)[1].split("  upstream-failure-review:",1)[0])

if __name__ == "__main__":
    unittest.main()
