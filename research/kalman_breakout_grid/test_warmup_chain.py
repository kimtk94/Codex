import unittest
from warmup_chain import parse_label,check_run,select_artifact,require_job,WORKFLOW

class WarmupChainTests(unittest.TestCase):
    def test_label(self):
        self.assertEqual(parse_label("grid-warmup-chain-123-456"),(123,456))
        for x in ("grid-warmup-chain-0-1","grid-warmup-chain-1-2;","grid-warmup-chain-1","grid-warmup-chain-01-2"):
            with self.assertRaises(ValueError): parse_label(x)
    def test_run_scope(self):
        r=dict(status="completed",event="pull_request",head_branch="b",head_repository=dict(full_name="r"),path=WORKFLOW)
        check_run(r,"r","b")
        for k,v in (("status","in_progress"),("event","push"),("head_branch","main"),("path","other"),("head_repository",None)):
            with self.assertRaises(ValueError): check_run(dict(r,**{k:v}),"r","b")
    def test_artifact(self):
        a=dict(id=1,name="x",expired=False,digest="sha256:"+"a"*64)
        self.assertEqual(select_artifact([a],"x"),a)
        for items in ([a,a],[dict(a,expired=True)],[dict(a,digest="bad")],[]):
            with self.assertRaises(ValueError): select_artifact(items,"x")
    def test_lineage_job(self):
        j=dict(name="warm",status="completed",conclusion="failure",steps=[dict(name="lineage",conclusion="success")])
        require_job([j],{"warm"},"lineage")
        with self.assertRaises(ValueError): require_job([j],{"warm"})
        with self.assertRaises(ValueError): require_job([dict(j,steps=[])],{"warm"},"lineage")

    def test_skipped_alternative_job(self):
        names={"training-warmup-resume-103h","training-warmup-chain"}
        step="Verify quote lineage and HOLD transitions"
        j=dict(name="training-warmup-chain",status="completed",conclusion="success",steps=[dict(name=step,conclusion="success")])
        skipped=dict(name="training-warmup-resume-103h",status="completed",conclusion="skipped")
        require_job([j,skipped],names,step)
        require_job([skipped,j],names,step)
        with self.assertRaises(ValueError): require_job([skipped],names,step)
        for conclusion in ("success","failure","cancelled",None):
            with self.assertRaises(ValueError):
                require_job([j,dict(skipped,conclusion=conclusion)],names,step)
        with self.assertRaises(ValueError): require_job([j,j],names,step)
