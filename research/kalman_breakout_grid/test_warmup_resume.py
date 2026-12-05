import json
import tempfile
import unittest
from pathlib import Path
from backfill_runner import run as train, atomic_json
from test_warmup_runner import dense
from warmup_runner import run
from warmup_resume import validate_checkpoint

class WarmupResumeTests(unittest.TestCase):
    def setup_checkpoint(self,root,downloader=dense):
        train(root/"training",1,downloader=dense)
        bundle=root/"bundle"
        result=run(root/"training",bundle/"warmup-workspace",downloader=downloader)
        atomic_json(bundle/"warmup-acquire.json",result)
        return bundle

    def test_success_reuse(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bundle=self.setup_checkpoint(root)
            self.assertEqual(validate_checkpoint(root/"training",bundle)["warmup_pairs"],2)
            result=run(root/"training",bundle/"warmup-workspace",downloader=lambda *a:self.fail("duplicate request"))
            self.assertEqual(result["attempts"],0)

    def test_failure_history_preserved(self):
        def broken(*args):
            raise OSError("503")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bundle=self.setup_checkpoint(root,broken)
            self.assertEqual(validate_checkpoint(root/"training",bundle)["held"],1)

    def test_summary_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bundle=self.setup_checkpoint(root)
            path=bundle/"warmup-acquire.json"
            obj=json.loads(path.read_text())
            obj["warmup_pairs"]=99
            atomic_json(path,obj)
            with self.assertRaises(ValueError):
                validate_checkpoint(root/"training",bundle)

    def test_cache_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bundle=self.setup_checkpoint(root)
            next(bundle.rglob("*.csv")).write_text("bad")
            with self.assertRaises(ValueError):
                validate_checkpoint(root/"training",bundle)

    def test_unexpected_entry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            bundle=self.setup_checkpoint(root)
            (bundle/"warmup-workspace"/".lock").mkdir()
            with self.assertRaises(ValueError):
                validate_checkpoint(root/"training",bundle)

if __name__ == "__main__":
    unittest.main()
