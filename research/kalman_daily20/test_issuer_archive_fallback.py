import json
from pathlib import Path
import tempfile
import unittest
import zipfile
from issuer_archive_fallback import open_verified, read_source, digest, REPORT, SID, URL, KIND, check_body

class ArchiveFallbackTests(unittest.TestCase):
    def test_zip_digest_and_duplicate_guard(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.zip"
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("x", b"test")
            with open_verified(p, digest(p.read_bytes())) as z:
                self.assertEqual(z.read("x"), b"test")
            with self.assertRaisesRegex(ValueError, "digest HOLD"):
                open_verified(p, "0"*64)

    def test_wrong_source_identity_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "a.zip"
            report = dict(research_only=True, production_writes=False, strategy_promoted=False,
                          source_finality_verified=0, issuer_action_payments_certified=0,
                          source_results={SID: dict(source_id=SID, url=URL+"?wrong", source_kind=KIND,
                                                   source_claim_independently_certified=False)})
            with zipfile.ZipFile(p, "w") as z:
                z.writestr(REPORT, json.dumps(report))
            with open_verified(p, digest(p.read_bytes())) as z:
                with self.assertRaisesRegex(ValueError, "source identity HOLD"):
                    read_source(z)

    def test_changed_body_rejected(self):
        with self.assertRaisesRegex(ValueError, "body digest HOLD"):
            check_body(b"x"*181715, {"body_bytes":181715, "body_sha256":"0"*64})
