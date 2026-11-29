import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from backfill_runner import run
from download_hour import SCALE


def fake(row, path):
    dt = datetime.strptime(row["hour_utc"], "%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    s = row["symbol"]
    path.write_text("timestamp,bid,ask\n" + dt.isoformat() + ",100,101\n")
    path.with_suffix(".manifest.json").write_text(json.dumps(dict(
        symbol=s, hour=dt.isoformat(), scale=SCALE[s],
        instrument_class=row["instrument_class"], status="PILOT_UNCERTIFIED",
        source=f"https://datafeed.dukascopy.com/datafeed/{s}/{dt.year:04d}/{dt.month-1:02d}/{dt.day:02d}/{dt.hour:02d}h_ticks.bi5",
        raw_sha256="a"*64, csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), rows=1)))


class BackfillRunnerTests(unittest.TestCase):
    def test_resume_budget_and_train_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = run(root, 2, downloader=fake)
            second = run(root, 3, downloader=fake)
            self.assertEqual(first["counts"], {"FETCHED_UNCERTIFIED": 2, "PENDING": 358})
            self.assertEqual(second["counts"], {"REUSED_UNCERTIFIED": 2, "FETCHED_UNCERTIFIED": 3, "PENDING": 355})
            self.assertFalse((root / "oos").exists())
            self.assertFalse((root / "validation").exists())
            self.assertEqual(first["plan_sha256"], second["plan_sha256"])

    def test_failed_pair_not_published_and_explicit_retry(self):
        def broken(row, path):
            path.write_text("partial")
            raise OSError("simulated failure")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(run(root, 1, downloader=broken)["counts"]["HOLD_FETCH"], 1)
            self.assertFalse(list(root.rglob("*.csv")))
            self.assertEqual(run(root, 1, downloader=fake)["counts"]["HOLD_PRIOR_FAILURE"], 1)
            self.assertEqual(run(root, 1, retry_hold=True, downloader=fake)["counts"]["FETCHED_UNCERTIFIED"], 1)
            self.assertFalse(list(root.rglob("*.hold.json")))

    def test_corrupt_cache_never_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=fake)
            path = next(root.rglob("*.csv"))
            path.write_text("corrupt")
            self.assertEqual(run(root, 1, downloader=fake)["counts"]["HOLD_CORRUPT"], 1)
            self.assertEqual(path.read_text(), "corrupt")

    def test_lock_limit_and_plan_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                run(root, 21, downloader=fake)
            (root / ".backfill-lock").mkdir()
            with self.assertRaises(FileExistsError):
                run(root, 1, downloader=fake)
            (root / ".backfill-lock").rmdir()
            (root / "plan.json").write_text("{}")
            with self.assertRaises(ValueError):
                run(root, 1, downloader=fake)


if __name__ == "__main__":
    unittest.main()
