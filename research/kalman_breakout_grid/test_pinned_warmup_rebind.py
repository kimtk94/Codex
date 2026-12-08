import unittest
from pinned_warmup_rebind import failed_training_job, select_pinned, full_page

class PinnedRebindTests(unittest.TestCase):
    def job(self):
        return dict(name="training-backfill-resume",status="completed",conclusion="failure",steps=[
            dict(name="Validate restored quote pairs before network calls",conclusion="success"),
            dict(name="Acquire at most five training hours including one eligible transient retry",conclusion="failure"),
            dict(name="Compute training quote quality diagnostics",conclusion="success"),
            dict(name="Run actions/upload-artifact@v4",conclusion="success")])
    def test_failed_source_requires_exact_steps(self):
        j=self.job()
        failed_training_job([j])
        for i in range(len(j["steps"])):
            with self.assertRaises(ValueError):
                failed_training_job([dict(j,steps=j["steps"][:i]+j["steps"][i+1:])])
        for conclusion in ("success","cancelled",None):
            with self.assertRaises(ValueError): failed_training_job([dict(j,conclusion=conclusion)])
        with self.assertRaises(ValueError): failed_training_job([j,j])
    def test_exact_pin_and_complete_page(self):
        a=dict(name="x",id=4,digest="sha256:"+"a"*64,expired=False)
        self.assertEqual(select_pinned([a],"x",4,"a"*64),a)
        for aid,digest in ((5,"a"*64),(4,"b"*64)):
            with self.assertRaises(ValueError): select_pinned([a],"x",aid,digest)
        self.assertEqual(full_page(dict(total_count=1,artifacts=[a]),"artifacts"),[a])
        with self.assertRaises(ValueError): full_page(dict(total_count=2,artifacts=[a]),"artifacts")
