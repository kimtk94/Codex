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
        self.assertIn('os.environ.get("RECOVERY_MAIN") == "true" and os.environ.get("RECOVERY_SNAPSHOT") == "true"', gate)
        self.assertIn("NBA_RECOVERY_REQUEST_HOLD", gate)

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

if __name__ == "__main__":
    unittest.main()
