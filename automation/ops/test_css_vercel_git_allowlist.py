"""Offline manual-only Vercel configuration contract for the Codex monorepo.

The current Git option and temporary legacy GitHub compatibility option must
both deny automatic deployment. Passing these tests does not prove Vercel has
adopted the configuration or suppressed deployment records.
"""
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = (
    "vercel.json",
    "apps/css-sales-workspace/vercel.json",
    "research/kalman_triple_barrier/web/vercel.json",
    "masteros/web/vercel.json",
)


class CssGitDeploymentTests(unittest.TestCase):
    def test_all_git_branches_disabled_at_every_known_root(self):
        for path in CONFIGS:
            with self.subTest(path=path):
                doc = json.loads((ROOT / path).read_text(encoding="utf-8"))
                self.assertIs(doc["git"]["deploymentEnabled"], False)

    def test_github_legacy_compatibility_at_every_known_root(self):
        for path in CONFIGS:
            with self.subTest(path=path):
                doc = json.loads((ROOT / path).read_text(encoding="utf-8"))
                self.assertIs(doc["github"]["enabled"], False)

    def test_no_deployment_bypass_or_sso_changes(self):
        for path in CONFIGS:
            with self.subTest(path=path):
                doc = json.loads((ROOT / path).read_text(encoding="utf-8"))
                for key in ("ignoreCommand", "passwordProtection", "ssoProtection", "deploymentPolicy"):
                    self.assertNotIn(key, doc)


if __name__ == "__main__":
    unittest.main()
