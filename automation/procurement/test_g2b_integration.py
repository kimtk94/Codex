"""Offline integration checks: all fixtures are synthetic and contain no operational data."""
import datetime as dt
import hashlib
import io
import json
import sqlite3
import tarfile
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import g2b_collector as collector
import g2b_import as importer
import g2b_coverage as coverage
import g2b_batch_receive as receiver
import g2b_live_wave as wave

class Tests(unittest.TestCase):
    def test_shards_import_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"source.sqlite"; dest=root/"master.sqlite"
            day=dt.date(2025,11,3)
            with closing(collector.connect(source)) as db:
                rows=[{"bidNtceNo":"SYNTH001","bidNtceOrd":"000","bidNtceNm":"genome sequencing"}]
                for term in ("genome","sequencing"):
                    collector.run_job(db,lambda u,p:(1,rows),"service",term,day,day+dt.timedelta(days=6))
            buf=io.BytesIO()
            with tarfile.open(fileobj=buf,mode="w:gz") as tar:
                tar.add(source,arcname="./notices.sqlite")
            payload=buf.getvalue(); digest=hashlib.sha256(payload).hexdigest()
            unpacked=root/"unpacked.sqlite"
            importer.extract_db(payload,digest,unpacked)
            self.assertTrue(importer.merge(dest,unpacked,digest,"synthetic"))
            self.assertFalse(importer.merge(dest,unpacked,digest,"synthetic"))
            with closing(collector.connect(dest)) as db:
                self.assertEqual(importer.summary(db)["record_versions"],1)
                self.assertEqual(importer.summary(db)["complete_jobs"],2)
                self.assertEqual(db.execute("SELECT count(*) FROM observations").fetchone()[0],2)
            c=coverage.completed_coverage(dest,day,day+dt.timedelta(days=6))
            self.assertEqual(len(c[("service","genome")]),7)
            self.assertEqual(len(c[("service","sequencing")]),7)
            with self.assertRaises(ValueError):importer.extract_db(payload,"0"*64,root/"invalid.sqlite")
    def test_unfinished_jobs_never_complete(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"db.sqlite"; day=dt.date(2025,1,1)
            with closing(collector.connect(p)) as db:
                def fail(url,params):raise collector.ApiError("synthetic error")
                with self.assertRaises(collector.ApiError):
                    collector.run_job(db,fail,"service","genome",day,day)
                self.assertEqual(db.execute("SELECT status FROM jobs").fetchone()[0],"failed")
            self.assertFalse(coverage.completed_coverage(p,day,day).get(("service","genome")))
    def test_receiver_wave_contract(self):
        for shard in wave.SHARDS:
            self.assertEqual(receiver.artifact_for("wave-20261208","collect-"+shard),"g2b-wave-20261208-"+shard+"-encrypted")
        with self.assertRaises(ValueError):receiver.artifact_for("wave-20261208","collect-untrusted")
        digest="a"*64
        self.assertEqual(receiver.digest_from_log("2026-12-08T03:00:00Z PLAINTEXT_SHA256: "+digest),digest)
        with self.assertRaises(ValueError):receiver.digest_from_log("PLAINTEXT_SHA256: "+digest+"\nPLAINTEXT_SHA256: "+"b"*64)
if __name__=="__main__":unittest.main(verbosity=2)
