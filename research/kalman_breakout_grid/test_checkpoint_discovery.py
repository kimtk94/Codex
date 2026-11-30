import unittest
from checkpoint_discovery import discover, WORKFLOW, KINDS

class DiscoveryTests(unittest.TestCase):
    def fixture(self, *, foreign=False, duplicate=False, skipped=False, expired=False,
                truncated=False, bad_path=False, digest_mismatch=False):
        repo, branch = "owner/repo", "research/test"
        def get(path):
            name = next((n for n in KINDS if "name="+n in path), None)
            if name:
                rid = list(KINDS).index(name)+1
                return {"total_count": 101 if truncated else 1, "artifacts": [
                    {"id":rid, "name":name, "expired":expired, "digest":"sha256:"+"a"*64,
                     "created_at":"2026-11-30T00:00:00Z",
                     "workflow_run":{"id":rid,"head_branch":branch}}]}
            rid = int(path.split("/runs/")[1].split("/")[0])
            name = list(KINDS)[rid-1]
            if "/jobs?" in path:
                return {"total_count":1,"jobs":[{"name":name,"status":"completed",
                        "conclusion":"skipped" if skipped else "failure"}]}
            if "/artifacts?" in path:
                item = {"id":rid,"name":name,"expired":False,
                        "digest":"sha256:"+("b" if digest_mismatch else "a")*64}
                return {"total_count":2 if duplicate else 1,
                        "artifacts":[item,item] if duplicate else [item]}
            return {"status":"completed","event":"pull_request","head_branch":branch,
                    "head_repository":{"full_name":"other/repo" if foreign else repo},
                    "path":"other.yml" if bad_path else WORKFLOW,"conclusion":"failure"}
        return discover(get,repo,branch)

    def test_partial_failure_candidate_only(self):
        report=self.fixture()
        self.assertEqual(report["status"],"CANDIDATE_ONLY")
        self.assertTrue(all(x["candidate"]["run_conclusion"]=="failure"
                            for x in report["candidates"].values()))

    def test_reject_foreign_wrong_workflow_skipped_duplicate_expired_digest(self):
        for flag in ("foreign","bad_path","skipped","duplicate","expired","digest_mismatch"):
            with self.subTest(flag=flag):
                self.assertTrue(all(x["candidate"] is None for x in
                    self.fixture(**{flag:True})["candidates"].values()))

    def test_bounded_scan_disclosed(self):
        self.assertTrue(all(x["truncated"] for x in
                            self.fixture(truncated=True)["candidates"].values()))

if __name__ == "__main__":
    unittest.main()
