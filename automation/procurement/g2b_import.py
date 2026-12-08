"""Import a G2B encrypted batch on the authorized local PC and merge validated SQLite data."""
import argparse
from contextlib import closing
import hashlib
import io
import json
import os
import re
import sqlite3
import tarfile
import tempfile
from pathlib import Path

from g2b_collector import connect, export_candidates, timestamp

SCHEMA = """
CREATE TABLE IF NOT EXISTS imports (
    digest TEXT PRIMARY KEY, run_id TEXT NOT NULL, imported_at TEXT NOT NULL
);
"""
TABLE_COLUMNS = {
    "records": ("id","kind","bid_no","bid_order","title","groups","payload","fetched_at"),
    "jobs": ("id","kind","term","begin_date","end_date","status","row_count","error","updated_at"),
    "observations": ("job_id","record_id"),
}

def extract_db(payload, expected, path):
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("batch hash mismatch")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
        members = [m for m in archive.getmembers() if m.name in ("./notices.sqlite","notices.sqlite")]
        if len(members) != 1 or not members[0].isfile() or members[0].size > 500_000_000:
            raise ValueError("expected one regular SQLite member")
        with archive.extractfile(members[0]) as source:
            path.write_bytes(source.read())

def merge(dest, source, digest, run_id):
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)) as src, closing(connect(dest)) as db, db:
        db.executescript(SCHEMA)
        if src.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("source SQLite integrity check failed")
        for table, expected in TABLE_COLUMNS.items():
            if tuple(r[1] for r in src.execute("PRAGMA table_info("+table+")")) != expected:
                raise ValueError("unexpected source schema: "+table)
        for rid,kind,raw in src.execute("SELECT id,kind,payload FROM records"):
            if hashlib.sha256((kind+"\x00"+raw).encode()).hexdigest() != rid:
                raise ValueError("record hash mismatch")
            if not isinstance(json.loads(raw),dict):
                raise ValueError("invalid record payload")
        if src.execute("SELECT count(*) FROM observations o LEFT JOIN records r ON r.id=o.record_id LEFT JOIN jobs j ON j.id=o.job_id WHERE r.id IS NULL OR j.id IS NULL").fetchone()[0]:
            raise ValueError("orphaned observation")
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM imports WHERE digest=?",(digest,)).fetchone():
            return False
        db.executemany("INSERT OR IGNORE INTO records VALUES(?,?,?,?,?,?,?,?)",src.execute("SELECT * FROM records"))
        for row in src.execute("SELECT * FROM jobs"):
            prior=db.execute("SELECT status,updated_at FROM jobs WHERE id=?",(row[0],)).fetchone()
            if not prior or (row[8]>=prior[1] and (prior[0]!="complete" or row[5]=="complete")):
                db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",row)
        db.executemany("INSERT OR IGNORE INTO observations VALUES(?,?)",src.execute("SELECT * FROM observations"))
        db.execute("INSERT INTO imports VALUES(?,?,?)",(digest,run_id,timestamp()))
    return True

def summary(db):
    return {
        "record_versions":db.execute("SELECT count(*) FROM records").fetchone()[0],
        "distinct_notice_numbers":db.execute("SELECT count(DISTINCT bid_no) FROM records WHERE bid_no<>''").fetchone()[0],
        "complete_jobs":db.execute("SELECT count(*) FROM jobs WHERE status='complete'").fetchone()[0],
        "failed_jobs":db.execute("SELECT count(*) FROM jobs WHERE status='failed'").fetchone()[0],
        "imports":db.execute("SELECT count(*) FROM imports").fetchone()[0],
    }

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",type=Path,required=True)
    p.add_argument("--sha256",required=True,help="plaintext SHA256 from trusted Actions log, never artifact content")
    p.add_argument("--key-dir",type=Path,required=True)
    p.add_argument("--run-id",required=True)
    p.add_argument("--db",type=Path,required=True)
    p.add_argument("--export",type=Path,required=True)
    a=p.parse_args()
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs7
    cert=x509.load_pem_x509_certificate((a.key_dir/"recipient.pem").read_bytes())
    key=serialization.load_pem_private_key((a.key_dir/"private.pem").read_bytes(),password=None)
    payload=pkcs7.pkcs7_decrypt_der(a.bundle.read_bytes(),cert,key,[])
    a.db.parent.mkdir(parents=True,exist_ok=True)
    a.export.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.db.parent) as temp:
        source=Path(temp)/"source.sqlite"
        extract_db(payload,a.sha256,source)
        imported=merge(a.db,source,a.sha256,a.run_id)
    with closing(connect(a.db)) as db:
        result=summary(db)
        result["new_import"]=imported
        tmp=a.export.with_suffix(a.export.suffix+".tmp")
        result["candidate_versions"]=export_candidates(db,tmp)
        os.replace(tmp,a.export)
    print(json.dumps(result))

if __name__=="__main__":
    main()
