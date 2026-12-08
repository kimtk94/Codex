"""Drive-first data store for procurement intelligence (single authorized publisher).
Only temporary local working copies; never put credentials or keys into snapshots.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path, PurePosixPath

SECTIONS=("data","awards","analysis","attachments")
EXT={".sqlite",".csv",".json",".jsonl",".pdf",".hwp",".hwpx",".docx",".xlsx",".zip",".ole"}
SNAPSHOT=re.compile(r"snapshot_\d{8}_\d{6}_KST(?:_[0-9a-f]{8})?")
DIGEST=re.compile(r"[0-9a-f]{64}")

def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()

VIEW="analysis/dashboard/dashboard.html"

def valid_path(s):
    p=PurePosixPath(s)
    if p.is_absolute() or len(p.parts)<2 or p.parts[0] not in SECTIONS or ".." in p.parts or "\\" in s or ":" in s or (p.suffix.lower() not in EXT and str(p)!=VIEW):
        raise ValueError("invalid manifest path")
    return p

def verify_local(d):
    m=json.loads((d/"MANIFEST.json").read_text(encoding="utf-8"))
    seen=set()
    for e in m["files"]:
        p=valid_path(e["path"]); rel=str(p)
        if rel in seen or not DIGEST.fullmatch(e["sha256"]):raise ValueError("invalid manifest entry")
        seen.add(rel)
        f=d.joinpath(*p.parts)
        if not f.is_file() or f.is_symlink() or f.stat().st_size!=e["bytes"] or sha(f)!=e["sha256"]:raise ValueError("snapshot mismatch: "+rel)
        if f.suffix==".sqlite":
            with closing(sqlite3.connect(f.resolve().as_uri()+"?mode=ro",uri=True)) as db:
                if db.execute("PRAGMA integrity_check").fetchone()!=("ok",):raise ValueError("database integrity failure")
    actual={p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}
    if actual!=seen|{"MANIFEST.json"}:raise ValueError("unexpected or missing snapshot files")
    if not {"data/procurement.sqlite","awards/awards.sqlite"}<=seen:raise ValueError("required databases absent")
    return m

def pointer(name,digest,count,parent=None):
    if not SNAPSHOT.fullmatch(name) or not DIGEST.fullmatch(digest):raise ValueError("invalid snapshot identity")
    return {"schema":1,"snapshot":name,"manifest_sha256":digest,"file_count":count,
            "previous_snapshot":parent,"authority":"Google Drive","local_role":"temporary working copy only"}

def parse_pointer(raw):
    p=json.loads(raw)
    if p["schema"]!=1:raise ValueError("unsupported pointer")
    pointer(p["snapshot"],p["manifest_sha256"],p["file_count"])
    if not isinstance(p["file_count"],int) or p["file_count"]<3:raise ValueError("invalid file count")
    return p

def encode(p):
    return (json.dumps(p,ensure_ascii=False,indent=2,sort_keys=True)+"\n").encode("utf-8")

class Drive:
    def __init__(self,folder,remote):
        if not re.fullmatch(r"[A-Za-z0-9_-]+",folder) or not re.fullmatch(r"[A-Za-z0-9_-]+:",remote):raise ValueError("invalid Drive configuration")
        self.folder=folder;self.remote=remote
    def run(self,*args,capture=False):
        return subprocess.run(["rclone",*map(str,args),"--drive-root-folder-id",self.folder,"--log-level","ERROR","--contimeout","20s","--timeout","90s"],check=True,stdout=subprocess.PIPE if capture else None).stdout
    def get(self,name):
        return self.run("cat",self.remote+name,capture=True)
    def current(self):
        return parse_pointer(self.get("CURRENT.json"))
    def write_pointer(self,p,initial=False):
        with tempfile.TemporaryDirectory(prefix="g2b-pointer-") as d:
            f=Path(d)/"CURRENT.json"; f.write_bytes(encode(p))
            self.run("copyto",f,self.remote+"CURRENT.json", "--immutable" if initial else "--ignore-times")
        if self.current()!=p:raise ValueError("pointer readback mismatch")
    def pull(self,d):
        p=self.current()
        if d.exists():raise ValueError("working path must not exist")
        d.mkdir(parents=True)
        self.run("copy",self.remote+p["snapshot"],d)
        if sha(d/"MANIFEST.json")!=p["manifest_sha256"]:raise ValueError("manifest digest mismatch")
        m=verify_local(d)
        if len(m["files"])+1!=p["file_count"]:raise ValueError("file count mismatch")
        return p
    def publish(self,work,base):
        # External orchestration must serialize publishers; check baseline twice.
        old=self.current()
        if old["snapshot"]!=base:raise ValueError("stale working copy")
        stamp=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("snapshot_%Y%m%d_%H%M%S_KST_")+uuid.uuid4().hex[:8]
        with tempfile.TemporaryDirectory(prefix="g2b-publish-") as tmp:
            d=Path(tmp)/stamp;d.mkdir()
            for section in SECTIONS:
                for src in (work/section).rglob("*"):
                    if not src.is_file() or src.is_symlink():continue
                    rel=src.relative_to(work).as_posix()
                    if src.suffix.lower() not in EXT and rel!=VIEW:continue
                    valid_path(rel)
                    dst=d/rel;dst.parent.mkdir(parents=True,exist_ok=True)
                    if src.suffix==".sqlite":
                        with closing(sqlite3.connect(src.resolve().as_uri()+"?mode=ro",uri=True)) as s,closing(sqlite3.connect(dst)) as t:s.backup(t)
                    else:shutil.copy2(src,dst)
            files=[{"path":p.relative_to(d).as_posix(),"bytes":p.stat().st_size,"sha256":sha(p)} for p in sorted(d.rglob("*")) if p.is_file()]
            (d/"MANIFEST.json").write_bytes(encode({"snapshot":stamp,"files":files}))
            verify_local(d)
            self.run("copy",d,self.remote+stamp,"--immutable")
            self.run("check",d,self.remote+stamp)
            p=pointer(stamp,sha(d/"MANIFEST.json"),len(files)+1,base)
            if self.get(stamp+"/MANIFEST.json")!=(d/"MANIFEST.json").read_bytes():raise ValueError("remote manifest mismatch")
            if self.current()!=old:raise ValueError("concurrent publication detected; snapshot not promoted")
            self.write_pointer(p)
            return p

class Tests(unittest.TestCase):
    def test_paths(self):
        for p in ("../private.pem","data/../../secret.csv","data/a.pem","data/C:/key.csv"):
            with self.assertRaises(ValueError):valid_path(p)
        self.assertEqual(str(valid_path("analysis/a.csv")),"analysis/a.csv")
        self.assertEqual(str(valid_path(VIEW)),VIEW)
        with self.assertRaises(ValueError):valid_path("attachments/a.html")
    def test_pointer(self):
        p=pointer("snapshot_20261208_125734_KST","a"*64,41)
        self.assertEqual(parse_pointer(encode(p)),p)
        with self.assertRaises(ValueError):pointer("../x","a"*64,41)
    def test_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);files=[]
            for rel in ("data/procurement.sqlite","awards/awards.sqlite"):
                p=d/rel;p.parent.mkdir()
                with closing(sqlite3.connect(p)) as db,db:db.execute("CREATE TABLE t(x)")
                files.append({"path":rel,"bytes":p.stat().st_size,"sha256":sha(p)})
            (d/"MANIFEST.json").write_bytes(encode({"files":files}))
            verify_local(d)
            (d/"data"/"procurement.sqlite").write_bytes(b"bad")
            with self.assertRaises(ValueError):verify_local(d)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("init","current","pull","publish","self-test"))
    p.add_argument("--folder",default=os.getenv("G2B_DRIVE_FOLDER_ID"));p.add_argument("--remote",default="gdrive:")
    p.add_argument("--snapshot");p.add_argument("--work",type=Path);p.add_argument("--base")
    a=p.parse_args()
    if a.action=="self-test":return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.folder:p.error("Drive folder ID required")
    drive=Drive(a.folder,a.remote)
    if a.action=="init":
        # Bootstrap only from an already verified local snapshot; do not overwrite current.
        if not a.work or not a.snapshot or not SNAPSHOT.fullmatch(a.snapshot):p.error("snapshot and local verified source required")
        m=verify_local(a.work)
        drive.run("check",a.work,drive.remote+a.snapshot)
        if drive.get(a.snapshot+"/MANIFEST.json")!=(a.work/"MANIFEST.json").read_bytes():raise ValueError("remote manifest mismatch")
        out=pointer(a.snapshot,sha(a.work/"MANIFEST.json"),len(m["files"])+1)
        drive.write_pointer(out,initial=True)
    elif a.action=="current":out=drive.current()
    elif a.action=="pull":
        if not a.work:p.error("new working directory required")
        out=drive.pull(a.work)
    else:
        if not a.work or not a.base:p.error("work directory and starting snapshot required")
        out=drive.publish(a.work,a.base)
    print(json.dumps(out,ensure_ascii=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
