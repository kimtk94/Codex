import copy
import unittest
from lead_report_stage_isolation import classify, REQUIRED, DASHBOARD

class IsolationTests(unittest.TestCase):
    def fixture(self):
        repo="owner/repo"
        run={"name":"SFDC Three Report Mail Digestion","head_branch":"main",
             "event":"schedule","conclusion":"failure","status":"completed",
             "repository":{"full_name":repo},"head_repository":{"full_name":repo}}
        jobs=[{"name":"validate-and-stage","conclusion":"failure",
               "steps":[{"name":n,"number":i+1,"conclusion":"success"}
                        for i,n in enumerate(REQUIRED)]+
                       [{"name":DASHBOARD,"number":len(REQUIRED)+1,"conclusion":"failure"}]},
              {"name":"mirror-quotation-details","conclusion":"skipped"}]
        return run,jobs,repo

    def test_dashboard_only_failure_is_review_not_apply(self):
        run,jobs,repo=self.fixture()
        r=classify(run,jobs,repo)
        self.assertEqual(r["state"],"STAGE_SUCCESS_DASHBOARD_FAILURE_REVIEW")
        self.assertFalse(r["apply_authorized"])

    def test_failed_or_skipped_source_blocks(self):
        for result in ("failure","skipped","cancelled",None):
            run,jobs,repo=self.fixture()
            jobs[0]["steps"][0]["conclusion"]=result
            self.assertEqual(classify(run,jobs,repo)["state"],"SOURCE_STAGE_HOLD")

    def test_wrong_repo_branch_event_or_missing_source_blocks(self):
        for key,val in (("head_branch","feature"),("event","pull_request"),
                        ("head_repository",{"full_name":"other/repo"})):
            run,jobs,repo=self.fixture()
            run[key]=val
            self.assertEqual(classify(run,jobs,repo)["state"],"UPSTREAM_IDENTITY_HOLD")
        run,jobs,repo=self.fixture()
        jobs[0]["steps"].pop(0)
        self.assertEqual(classify(run,jobs,repo)["state"],"STEP_IDENTITY_HOLD")

    def test_duplicate_and_other_failure_block(self):
        run,jobs,repo=self.fixture()
        jobs[0]["steps"].append(copy.deepcopy(jobs[0]["steps"][0]))
        self.assertEqual(classify(run,jobs,repo)["state"],"STEP_IDENTITY_HOLD")
        run,jobs,repo=self.fixture()
        jobs[1]["conclusion"]="failure"
        self.assertEqual(classify(run,jobs,repo)["state"],"OTHER_JOB_FAILURE_HOLD")

    def test_wrong_step_order_blocks(self):
        run,jobs,repo=self.fixture()
        jobs[0]["steps"][0]["number"]=999
        self.assertEqual(classify(run,jobs,repo)["state"],"STEP_ORDER_HOLD")

if __name__=="__main__":
    unittest.main()
