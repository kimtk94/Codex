"""Offline-only acquisition journal contract. No provider integration or prices."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

QUARANTINE = {("XAUUSD", "2024-08-20T00"), ("XAUUSD", "2024-06-19T08")}
QUEUE = [("EURUSD", "2024-06-19T08"), ("EURUSD", "2024-06-19T09")]

def require(ok, reason):
    if not ok:
        raise ValueError(reason)

def guard(keys, expected, prior_attempts, *, synthetic=False, history_complete=False, authorized=False):
    require(synthetic is True, "OFFLINE_ONLY")
    require(history_complete is True and authorized is True, "HISTORY_OR_AUTHORIZATION_HOLD")
    require(1 <= len(keys) <= 2 and len(set(keys)) == len(keys), "BATCH_HOLD")
    require(keys == expected, "QUEUE_HOLD")
    require(not set(keys) & (QUARANTINE | prior_attempts), "PRIOR_OR_QUARANTINE_HOLD")

def digest(key):
    return hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()

def durable_write(path, record):
    # Exclusive creation: cannot overwrite a prior intent or outcome.
    with path.open("x", encoding="utf-8") as f:
        json.dump(record, f, sort_keys=True, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    # Persist directory entry on the Linux runner.
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def execute_fixture(root, keys, *, outcomes, fail_audit=False, crash_after_intent=False,
                    history_complete=False, authorized=False, expected=None):
    """Only deterministic synthetic outcomes; no callable downloader or network."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    expected = QUEUE if expected is None else expected
    prior = set()
    for p in root.glob("*/intent.json"):
        prior.add(tuple(json.loads(p.read_text())["key"]))
    require(not any(p.is_dir() and not (p/"intent.json").is_file() for p in root.iterdir()), "UNRESOLVED_RESERVATION_HOLD")
    require(not any(not (p.parent/"outcome.json").is_file() for p in root.glob("*/intent.json")), "UNRESOLVED_INTENT_HOLD")
    guard(keys, expected, prior, synthetic=True, history_complete=history_complete, authorized=authorized)
    require(len(outcomes) == len(keys) and all(x in ("SUCCESS", "FAILURE") for x in outcomes), "FIXTURE_HOLD")
    for key, outcome in zip(keys, outcomes):
        slot = root/digest(key)
        slot.mkdir()  # existing reservation blocks duplicate, even after crash
        durable_write(slot/"intent.json", {"key": key, "status":"INTENT", "synthetic":True})
        if crash_after_intent:
            raise RuntimeError("SIMULATED_INTERRUPTION")
        durable_write(slot/"outcome.json", {"key": key, "status":outcome, "synthetic":True})
        if fail_audit:
            raise RuntimeError("SIMULATED_POST_OUTCOME_AUDIT_HOLD")
        durable_write(slot/"audit.json", {"key": key, "status":"PASS" if outcome=="SUCCESS" else "HOLD"})
        if outcome == "FAILURE":
            raise RuntimeError("SYNTHETIC_ACQUISITION_HOLD")

class Contract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
    def run_fixture(self, keys=QUEUE, outcomes=("SUCCESS","SUCCESS"), **kw):
        return execute_fixture(self.root, keys, outcomes=outcomes, history_complete=kw.pop("history_complete",True), authorized=kw.pop("authorized",True), **kw)
    def test_history(self):
        with self.assertRaisesRegex(ValueError,"HISTORY"): self.run_fixture(history_complete=False)
        self.assertEqual(list(self.root.iterdir()),[])
    def test_authorization(self):
        with self.assertRaisesRegex(ValueError,"AUTHORIZATION"): self.run_fixture(authorized=False)
    def test_offline_only(self):
        with self.assertRaisesRegex(ValueError,"OFFLINE"): guard(QUEUE,QUEUE,set(),history_complete=True,authorized=True)
    def test_order(self):
        with self.assertRaisesRegex(ValueError,"QUEUE"): self.run_fixture(keys=QUEUE[::-1])
    def test_duplicate(self):
        with self.assertRaisesRegex(ValueError,"BATCH"): self.run_fixture(keys=[QUEUE[0]]*2)
    def test_batch(self):
        with self.assertRaisesRegex(ValueError,"BATCH"): self.run_fixture(keys=QUEUE+[("EURUSD","2024-06-19T10")])
    def test_quarantine(self):
        q=[sorted(QUARANTINE)[0]]
        with self.assertRaisesRegex(ValueError,"QUARANTINE"): self.run_fixture(keys=q,expected=q,outcomes=("SUCCESS",))
    def test_success(self):
        self.run_fixture()
        self.assertEqual(len(list(self.root.glob("*/outcome.json"))),2)
        self.assertEqual(len(list(self.root.glob("*/audit.json"))),2)
    def test_failure_stops(self):
        with self.assertRaisesRegex(RuntimeError,"ACQUISITION"): self.run_fixture(outcomes=("FAILURE","SUCCESS"))
        self.assertEqual(len(list(self.root.glob("*/outcome.json"))),1)
        self.assertFalse((self.root/digest(QUEUE[1])).exists())
    def test_partial_failure(self):
        with self.assertRaises(RuntimeError): self.run_fixture(outcomes=("SUCCESS","FAILURE"))
        self.assertEqual([json.loads((self.root/digest(k)/"outcome.json").read_text())["status"] for k in QUEUE],["SUCCESS","FAILURE"])
    def test_audit_failure_preserves_outcome(self):
        with self.assertRaisesRegex(RuntimeError,"AUDIT"): self.run_fixture(fail_audit=True)
        self.assertEqual(json.loads((self.root/digest(QUEUE[0])/"outcome.json").read_text())["status"],"SUCCESS")
        self.assertFalse((self.root/digest(QUEUE[0])/"audit.json").exists())
        with self.assertRaisesRegex(ValueError,"PRIOR"): self.run_fixture()
    def test_interruption_blocks_retry(self):
        with self.assertRaisesRegex(RuntimeError,"INTERRUPTION"): self.run_fixture(crash_after_intent=True)
        self.assertTrue((self.root/digest(QUEUE[0])/"intent.json").exists())
        self.assertFalse((self.root/digest(QUEUE[0])/"outcome.json").exists())
        with self.assertRaisesRegex(ValueError,"UNRESOLVED"): self.run_fixture()
    def test_empty_reservation_blocks(self):
        (self.root/digest(QUEUE[0])).mkdir()
        with self.assertRaisesRegex(ValueError,"RESERVATION"): self.run_fixture()
    def test_completed_attempt_cannot_repeat(self):
        self.run_fixture()
        with self.assertRaisesRegex(ValueError,"PRIOR"): self.run_fixture()

if __name__ == "__main__":
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Contract))
    Path("offline-attempt-journal-report.json").write_text(json.dumps({
        "status":"SYNTHETIC_PASS" if result.wasSuccessful() else "SYNTHETIC_FAIL",
        "tests":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),
        "provider_calls":0,"history_complete":False,"capture_authorized":False,
        "new_ready":0,"oos_access":False,"production_writes":False
    },indent=2)+"\n")
    raise SystemExit(0 if result.wasSuccessful() else 1)
