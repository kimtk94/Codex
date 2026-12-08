import unittest
from checkpoint_discovery import discover, WORKFLOW, KINDS

class DiscoveryTests(unittest.TestCase):
    def fixture(self, *, foreign=False, duplicate=False, skipped=False, expired=False,
                truncated=False, bad_path=False, digest_mismatch=False,
                missing_chain_step=False, missing_lineage=False):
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
                job_name = "training-warmup-chain" if name == "training-warmup-candidate-chain" else name
                return {"total_count":1,"jobs":[{"name":job_name,"status":"completed",
                        "conclusion":"skipped" if skipped else "failure",
                        "steps":[] if missing_chain_step else [{"name":"Verify quote lineage and HOLD transitions",
                                                               "conclusion":"success"}]}]}
            if "/artifacts?" in path:
                item = {"id":rid,"name":name,"expired":False,
                        "digest":"sha256:"+("b" if digest_mismatch else "a")*64}
                items = [item,item] if duplicate else [item]
                if name == "training-warmup-candidate-chain" and not missing_lineage:
                    items.append({"id":99,"name":"training-warmup-lineage-chain",
                                  "expired":False,"digest":"sha256:"+"c"*64})
                return {"total_count":len(items),"artifacts":items}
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

    def test_chain_metadata_is_separate_and_requires_rebind(self):
        key = "training-warmup-candidate-chain"
        candidate = self.fixture()["candidates"][key]["candidate"]
        self.assertEqual(candidate["lineage_artifact_id"],99)
        self.assertTrue(candidate["requires_training_rebind"])
        for flag in ("missing_chain_step","missing_lineage"):
            with self.subTest(flag=flag):
                report = self.fixture(**{flag:True})
                self.assertIsNone(report["candidates"][key]["candidate"])
                self.assertIsNotNone(report["candidates"]["training-warmup-smoke"]["candidate"])

    def test_bounded_scan_disclosed(self):
        self.assertTrue(all(x["truncated"] for x in
                            self.fixture(truncated=True)["candidates"].values()))

if __name__ == "__main__":
    unittest.main()
