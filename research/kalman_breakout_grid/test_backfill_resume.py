import tempfile
import unittest
from pathlib import Path
from backfill_runner import run
from backfill_resume import validate_restore
from test_backfill_runner import fake


class BackfillResumeTests(unittest.TestCase):
    def test_valid_restore_and_next_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 2, downloader=fake)
            self.assertEqual(validate_restore(root), dict(reusable_uncertified=2, prior_hold=0, pending=358))
            self.assertEqual(run(root, 1, downloader=fake)["counts"]["REUSED_UNCERTIFIED"], 2)
            self.assertEqual(validate_restore(root)["reusable_uncertified"], 3)

    def test_corrupt_and_unplanned_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=fake)
            csv = next(root.rglob("*.csv"))
            original = csv.read_bytes()
            csv.write_text("corrupt")
            with self.assertRaises(ValueError):
                validate_restore(root)
            csv.write_bytes(original)
            (root / "oos").mkdir()
            with self.assertRaises(ValueError):
                validate_restore(root)

    def test_partial_and_hold_rejected_or_counted(self):
        def broken(row, path):
            raise OSError("synthetic failure")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=broken)
            self.assertEqual(validate_restore(root)["prior_hold"], 1)
            run(root, 1, downloader=fake)
            next(root.rglob("*.manifest.json")).unlink()
            with self.assertRaises(ValueError):
                validate_restore(root)

    def test_plan_change_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=fake)
            (root / "plan.json").write_text("{}")
            with self.assertRaises(ValueError):
                validate_restore(root)


if __name__ == "__main__":
    unittest.main()
