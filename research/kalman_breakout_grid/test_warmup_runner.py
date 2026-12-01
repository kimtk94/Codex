import hashlib
import json
import subprocess
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from backfill_runner import run as train
from test_backfill_runner import fake
from warmup_runner import run

def dense(row,path):
    fake(row,path)
    stamp=datetime.fromisoformat(json.loads(path.with_suffix(".manifest.json").read_text())["hour"])
    path.write_text("timestamp,bid,ask\n"+"".join(f"{(stamp+timedelta(minutes=i)).isoformat()},100,101\n" for i in range(60)))
    m=json.loads(path.with_suffix(".manifest.json").read_text())
    m.update(rows=60,csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    path.with_suffix(".manifest.json").write_text(json.dumps(m))

class WarmupRunnerTests(unittest.TestCase):
    def test_existing_target_priority_and_reuse(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            calls=[]
            def fetch(row,path):
                calls.append((row["symbol"],row["hour_utc"]))
                dense(row,path)
            first=run(root/"train",root/"warm",downloader=fetch)
            self.assertEqual(first["acquired"],2)
            self.assertEqual(first["readiness"]["READY_UNCERTIFIED"],1)
            self.assertEqual(calls,[("XAUUSD","2024-01-09T23"),("XAUUSD","2024-01-10T00")])
            second=run(root/"train",root/"warm",downloader=fetch)
            self.assertEqual(second["attempts"],0)
            self.assertEqual(second["warmup_pairs"],2)

    def test_unrepresented_target_date_priority(self):
        from backfill_plan import build_plan
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            first=run(root/"train",root/"warm",downloader=dense)
            self.assertEqual(first["readiness"]["READY_UNCERTIFIED"],1)
            # Add two frozen training targets, one from the represented date
            # and one from the next date. Both need two warmup hours.
            targets=[r for r in build_plan()["rows"] if r["split"]=="train"
                     and r["symbol"]=="XAUUSD" and r["hour_utc"] in
                     ("2024-01-10T10","2024-01-23T10")]
            self.assertEqual(len(targets),2)
            for row in targets:
                hour=row["hour_utc"]
                path=root/"train"/"train"/row["symbol"]/hour/(hour+".csv")
                path.parent.mkdir(parents=True)
                dense(row,path)
            calls=[]
            def fetch(row,path):
                calls.append((row["symbol"],row["hour_utc"]))
                dense(row,path)
            second=run(root/"train",root/"warm",downloader=fetch)
            self.assertEqual(calls,[("XAUUSD","2024-01-23T08"),
                                    ("XAUUSD","2024-01-23T09")])
            self.assertEqual(second["readiness"]["READY_UNCERTIFIED"],2)
            self.assertEqual(second["warmup_pairs"],4)

    def test_failure_stops_and_persists(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            def bad(row,path):
                raise OSError("503")
            first=run(root/"train",root/"warm",downloader=bad)
            self.assertEqual((first["attempts"],first["acquired"],first["held"]),(1,0,1))
            second=run(root/"train",root/"warm",downloader=dense)
            self.assertEqual((second["attempts"],second["acquired"],second["held"]),(0,0,1))
            self.assertEqual(second["blocked_target_blocks"],1)
            self.assertEqual(second["readiness"]["READY_UNCERTIFIED"],0)

    def test_blocked_target_does_not_consume_remaining_budget(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",2,downloader=dense)
            def bad(row,path):
                raise OSError("provider failure")
            first=run(root/"train",root/"warm",downloader=bad)
            self.assertEqual(first["held"],1)
            calls=[]
            def good(row,path):
                calls.append((row["symbol"],row["hour_utc"]))
                dense(row,path)
            second=run(root/"train",root/"warm",downloader=good)
            self.assertEqual(second["blocked_target_blocks"],1)
            self.assertEqual(calls,[("EURUSD","2024-01-09T23"),("EURUSD","2024-01-10T00")])
            self.assertEqual(second["readiness"]["READY_UNCERTIFIED"],1)

    def test_sparse_not_published(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            result=run(root/"train",root/"warm",downloader=fake)
            self.assertEqual(result["warmup_pairs"],0)
            self.assertEqual(result["held"],1)
            quality=result["failure"]["quality"]
            self.assertEqual(quality["minute_coverage"],1)
            self.assertEqual(quality["required_minutes"],60)
            self.assertEqual(quality["max_gap_including_edges_seconds"],3600)
            self.assertEqual(quality["max_allowed_gap_seconds"],120)
            self.assertTrue(quality["incomplete_minutes"])
            self.assertTrue(quality["excessive_gap"])
            self.assertEqual(result["failure"]["failure"]["category"],"DATA_VALIDATION")
            self.assertFalse(result["failure"]["failure"]["retry_candidate"])

    def test_provider_failure_is_structured_and_redacted(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            def bad(row,path):
                raise subprocess.CalledProcessError(1,["private-path"],
                    stderr="private-token\nurllib.error.HTTPError: HTTP Error 503: Service Unavailable")
            result=run(root/"train",root/"warm",downloader=bad)
            failure=result["failure"]
            self.assertEqual(failure["failure"]["category"],"HTTP_TRANSIENT")
            self.assertEqual(failure["failure"]["http_status"],503)
            self.assertEqual(failure["failure"]["stage"],"fetch")
            self.assertNotIn("quality",failure)
            state=(root/"warm"/"state.json").read_text()
            self.assertNotIn("private-token",state)
            self.assertNotIn("private-path",state)
            self.assertEqual(json.loads(state)["holds"]["XAUUSD|2024-01-09T23"],failure)

    def test_transient_retry_completes_block_and_clears_hold(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            def fail_second(row,path):
                if row["hour_utc"].endswith("T00"):
                    raise subprocess.CalledProcessError(1,["download"],
                        stderr="urllib.error.HTTPError: HTTP Error 503: Service Unavailable")
                dense(row,path)
            first=run(root/"train",root/"warm",downloader=fail_second)
            self.assertEqual((first["acquired"],first["held"]),(1,1))
            second=run(root/"train",root/"warm",downloader=dense,retry_transient=True)
            self.assertEqual((second["attempts"],second["transient_retry_attempts"],second["held"]),(1,1,0))
            self.assertEqual(second["readiness"]["READY_UNCERTIFIED"],1)

    def test_transient_retry_cap_and_no_legacy_retry(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            def bad(row,path):
                raise subprocess.CalledProcessError(1,["download"],
                    stderr="urllib.error.HTTPError: HTTP Error 503: Service Unavailable")
            run(root/"train",root/"warm",downloader=bad)
            for count in (1,2):
                result=run(root/"train",root/"warm",downloader=bad,retry_transient=True)
                self.assertEqual(result["transient_retry_attempts"],1)
                self.assertEqual(result["failure"]["transient_retries"],count)
            final=run(root/"train",root/"warm",downloader=lambda *a:self.fail("retry cap"),
                      retry_transient=True)
            self.assertEqual(final["attempts"],0)
            self.assertEqual(final["held"],1)
            state_path=root/"warm"/"state.json"
            state=json.loads(state_path.read_text())
            state["holds"]["XAUUSD|2024-01-09T23"].pop("failure")
            state_path.write_text(json.dumps(state))
            self.assertEqual(run(root/"train",root/"warm",downloader=lambda *a:self.fail("legacy retry"),
                                 retry_transient=True)["attempts"],0)

    def test_coverage_failure_never_auto_retried(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            run(root/"train",root/"warm",downloader=fake)
            result=run(root/"train",root/"warm",downloader=lambda *a:self.fail("quality retry"),
                       retry_transient=True)
            self.assertEqual(result["attempts"],0)
            self.assertEqual(result["transient_retry_attempts"],0)
            self.assertEqual(result["blocked_target_blocks"],1)

    def test_ineligible_target_does_not_consume_download_budget(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            def missing_minute(row,path):
                dense(row,path)
                if row["symbol"]=="XAUUSD":
                    lines=path.read_text().splitlines()
                    del lines[9]
                    path.write_text("\n".join(lines)+"\n")
                    m=json.loads(path.with_suffix(".manifest.json").read_text())
                    m.update(rows=59,csv_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
                    path.with_suffix(".manifest.json").write_text(json.dumps(m))
            train(root/"train",2,downloader=missing_minute)
            from training_eligibility import audit
            self.assertEqual(audit(root/"train")["strict_hold"],1)
            calls=[]
            def good(row,path):
                calls.append((row["symbol"],row["hour_utc"]))
                dense(row,path)
            before={str(p):p.read_bytes() for p in (root/"train").rglob("*") if p.is_file()}
            result=run(root/"train",root/"warm",downloader=good)
            self.assertEqual(result["acquired"],2)
            self.assertEqual(calls,[("EURUSD","2024-01-09T23"),("EURUSD","2024-01-10T00")])
            self.assertEqual(result["readiness"]["READY_UNCERTIFIED"],1)
            second=run(root/"train",root/"warm",downloader=lambda *a:self.fail("ineligible target download"))
            self.assertEqual(second["attempts"],0)
            self.assertEqual(before,{str(p):p.read_bytes() for p in (root/"train").rglob("*") if p.is_file()})

    def test_sparse_only_target_never_fetches(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=fake)
            result=run(root/"train",root/"warm",downloader=lambda *a:self.fail("ineligible target download"))
            self.assertEqual((result["attempts"],result["acquired"],result["held"]),(0,0,0))
            self.assertEqual(result["readiness"]["READY_UNCERTIFIED"],0)

    def test_bounds_and_separate_root(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            for limit in (0,3,True):
                with self.assertRaises(ValueError):
                    run(root/"train",root/"warm",limit,downloader=dense)
            with self.assertRaises(ValueError):
                run(root/"train",root/"train"/"warm",downloader=dense)

    def test_corrupt_cache_blocks_network(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            train(root/"train",1,downloader=dense)
            run(root/"train",root/"warm",1,downloader=dense)
            next((root/"warm"/"cache").rglob("*.csv")).write_text("bad")
            with self.assertRaises(ValueError):
                run(root/"train",root/"warm",downloader=lambda *a:self.fail("network call"))

if __name__ == "__main__":
    unittest.main()
