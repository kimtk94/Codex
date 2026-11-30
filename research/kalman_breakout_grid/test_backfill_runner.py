import hashlib
import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from backfill_runner import run, failure_record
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

    def test_structured_failure_categories(self):
        cases = [
            ("urllib.error.HTTPError: HTTP Error 503: Service Unavailable", "HTTP_TRANSIENT", 503, True),
            ("urllib.error.HTTPError: HTTP Error 429: Too Many Requests", "HTTP_TRANSIENT", 429, True),
            ("urllib.error.HTTPError: HTTP Error 404: Not Found", "HTTP_NOT_FOUND", 404, False),
            ("urllib.error.HTTPError: HTTP Error 403: Forbidden", "HTTP_OTHER", 403, False),
            ("urllib.error.URLError: <urlopen error [Errno 104] Connection reset by peer>", "CONNECTION_RESET", None, True),
            ("urllib.error.URLError: <urlopen error timed out>", "TIMEOUT", None, True),
            ("TimeoutError: timed out", "TIMEOUT", None, True),
            ("urllib.error.URLError: <urlopen error DNS failure>", "NETWORK_OTHER", None, True),
            ("_lzma.LZMAError: corrupt data", "SOURCE_DATA_INVALID", None, False),
            ("ValueError: invalid quote ordering or prices", "SOURCE_DATA_INVALID", None, False),
            ("arbitrary private output", "SUBPROCESS_UNKNOWN", None, False),
        ]
        for stderr, category, code, retry in cases:
            with self.subTest(category=category, code=code):
                exc = subprocess.CalledProcessError(1, ["private-path"], stderr="private-token\n" + stderr)
                self.assertEqual(failure_record(exc, "fetch"), dict(schema_version=1, stage="fetch",
                    category=category, http_status=code, retry_candidate=retry))
        self.assertEqual(failure_record(subprocess.TimeoutExpired(["secret"], 180), "fetch")["category"], "TIMEOUT")
        self.assertEqual(failure_record(ValueError("secret"), "validate")["category"], "DATA_VALIDATION")
        self.assertEqual(failure_record(OSError("secret"), "publish")["category"], "PUBLISH_FAILURE")

    def test_structured_hold_persistence_and_legacy_restore(self):
        from backfill_resume import validate_restore
        def failed(row, path):
            raise subprocess.CalledProcessError(1, ["private-path"],
                stderr="private-token\nurllib.error.HTTPError: HTTP Error 503: Service Unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = run(root, 1, downloader=failed)
            hold = next(root.rglob("*.hold.json"))
            record = json.loads(hold.read_text())
            self.assertEqual(record["failure"]["http_status"], 503)
            self.assertTrue(record["failure"]["retry_candidate"])
            self.assertNotIn("private-token", hold.read_text())
            self.assertNotIn("private-path", hold.read_text())
            self.assertEqual(report["counts"]["HOLD_FETCH"], 1)
            self.assertEqual(validate_restore(root)["prior_hold"], 1)
            record.pop("failure")
            record["error"] = "legacy subprocess failure"
            hold.write_text(json.dumps(record))
            self.assertEqual(validate_restore(root)["prior_hold"], 1)

    def test_validation_stage_is_not_network_retry(self):
        def broken(row, path):
            fake(row, path)
            path.write_text("corrupt")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=broken)
            failure = json.loads(next(root.rglob("*.hold.json")).read_text())["failure"]
            self.assertEqual(failure["category"], "DATA_VALIDATION")
            self.assertFalse(failure["retry_candidate"])
            self.assertFalse(list(root.rglob("*.csv")))

    def test_selective_retry_budget_and_persistent_cap(self):
        def transient(row, path):
            raise subprocess.CalledProcessError(1, ["download"],
                stderr="urllib.error.HTTPError: HTTP Error 503: Service Unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 2, downloader=transient)
            holds = sorted(root.rglob("*.hold.json"))
            self.assertEqual(len(holds), 2)
            for expected in (1, 2):
                result = run(root, 1, downloader=transient, retry_transient=True)
                self.assertEqual(result["attempts"], 1)
                self.assertEqual(result["transient_retry_attempts"], 1)
                self.assertEqual(max(json.loads(p.read_text()).get("transient_retries", 0)
                                     for p in holds), expected)
            result = run(root, 1, downloader=fake, retry_transient=True)
            self.assertEqual(result["transient_retry_attempts"], 1)
            self.assertEqual(result["counts"]["FETCHED_UNCERTIFIED"], 1)
            self.assertEqual(len(list(root.rglob("*.hold.json"))), 1)
            result = run(root, 1, downloader=fake, retry_transient=True)
            self.assertEqual(result["transient_retry_attempts"], 0)
            self.assertEqual(result["counts"]["HOLD_PRIOR_FAILURE"], 1)

    def test_selective_retry_excludes_legacy_and_invalid_records(self):
        from backfill_runner import transient_retry_count
        def transient(row, path):
            raise subprocess.CalledProcessError(1, ["download"],
                stderr="urllib.error.HTTPError: HTTP Error 503: Service Unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 1, downloader=transient)
            hold = next(root.rglob("*.hold.json"))
            original = json.loads(hold.read_text())
            from backfill_plan import build_plan
            row = next(r for r in build_plan()["rows"] if r["symbol"] == original["symbol"]
                       and r["hour_utc"] == original["hour_utc"] and r["split"] == "train")
            self.assertEqual(transient_retry_count(hold, row), 0)
            import copy
            for patch in ({"failure": None}, {"symbol": "OTHER"}, {"transient_retries": True},
                          {"transient_retries": 2}, {"transient_retries": -1},
                          {"failure": dict(original["failure"], stage="validate")},
                          {"failure": dict(original["failure"], http_status=404)},
                          {"failure": dict(original["failure"], category="NETWORK_OTHER", http_status=None)},
                          {"failure": dict(original["failure"], retry_candidate=False)}):
                bad = copy.deepcopy(original)
                bad.update(patch)
                hold.write_text(json.dumps(bad))
                self.assertIsNone(transient_retry_count(hold, row))
            hold.write_text(json.dumps(dict(original, failure=None)))
            report = run(root, 1, downloader=fake, retry_transient=True)
            self.assertEqual(report["transient_retry_attempts"], 0)
            self.assertEqual(report["counts"]["HOLD_PRIOR_FAILURE"], 1)
            with self.assertRaises(ValueError):
                run(root, 1, retry_hold=True, retry_transient=True, downloader=fake)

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
