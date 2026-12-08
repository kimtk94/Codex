"""Publish a derived, private HTML view of the current verified Drive snapshot.
Does not alter CURRENT.json or copy operational data to GitHub. No permanent PC data.
"""
import argparse,datetime as dt,json,shutil,sqlite3,tempfile,unittest
from contextlib import closing
from pathlib import Path
from g2b_drive_store import Drive,sha,valid_path
from g2b_dashboard_view import make
from g2b_next_wave_plan import plan

REQUIRED=("analysis/dashboard/dashboard.json","analysis/dashboard/company_awards.csv",
 "analysis/dashboard/agency_awards.csv","analysis/dashboard/primary_service_awards.csv",
 "analysis/opportunities/review_queue.csv","analysis/commercial_review/repeat_similarity_review.csv",
 "analysis/spec_review/document_queue.json","data/procurement.sqlite","data/backfill-baseline.json")

def required_entries(manifest):
    entries={}
    for e in manifest["files"]:
        key=str(valid_path(e["path"]))
        if key in entries:raise ValueError("duplicate manifest path")
        entries[key]=e
    if not set(REQUIRED)<=entries.keys():raise ValueError("snapshot lacks required dashboard inputs")
    return {k:entries[k] for k in REQUIRED}

def verify_subset(work,entries):
    actual={p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()}
    if actual!=set(entries):raise ValueError("unexpected subset files")
    for name,e in entries.items():
        p=work/name
        if p.is_symlink() or p.stat().st_size!=e["bytes"] or sha(p)!=e["sha256"]:raise ValueError("source integrity mismatch: "+name)
    with closing(sqlite3.connect((work/"data/procurement.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        if db.execute("pragma integrity_check").fetchone()!=("ok",):raise ValueError("source DB integrity")
    return True

def execute(drive):
    current=drive.current()
    snapshot=current["snapshot"]
    with tempfile.TemporaryDirectory(prefix="g2b-private-view-") as tmp:
        root=Path(tmp);work=root/"source";work.mkdir();out=root/"view";out.mkdir()
        manifest=root/"MANIFEST.json";manifest.write_bytes(drive.get(snapshot+"/MANIFEST.json"))
        if sha(manifest)!=current["manifest_sha256"]:raise ValueError("source manifest mismatch")
        entries=required_entries(json.loads(manifest.read_text(encoding="utf-8")))
        files=root/"files.txt";files.write_text("\n".join(entries)+"\n",encoding="utf-8")
        drive.run("copy",drive.remote+snapshot,work,"--files-from",files)
        verify_subset(work,entries)
        view=make(work)
        shutil.copy2(work/"analysis/dashboard/dashboard.html",out/"dashboard.html")
        coverage=json.loads((work/"data/backfill-baseline.json").read_text(encoding="utf-8"))
        next_plan=plan(work/"data/procurement.sqlite",dt.date.fromisoformat(coverage["end"]),700,40)
        (out/"next_wave.json").write_text(json.dumps(next_plan,ensure_ascii=False,indent=2),encoding="utf-8")
        provenance={"source_snapshot":snapshot,"source_manifest_sha256":current["manifest_sha256"],
          "source_files":{k:e["sha256"] for k,e in entries.items()},
          "outputs":{p.name:sha(p) for p in out.iterdir() if p.is_file()},
          "purpose":"derived private view; CURRENT.json remains unchanged; next wave is planning only"}
        (out/"SOURCE.json").write_text(json.dumps(provenance,ensure_ascii=False,indent=2,sort_keys=True),encoding="utf-8")
        target="views/"+snapshot
        if drive.current()!=current:raise ValueError("source changed; repeat on latest snapshot")
        drive.run("copy",out,drive.remote+target,"--immutable")
        drive.run("check",out,drive.remote+target)
        if drive.get(target+"/SOURCE.json")!=(out/"SOURCE.json").read_bytes():raise ValueError("view provenance readback")
        if drive.current()!=current:raise ValueError("historical view stored; current source changed")
        print(json.dumps({"source_snapshot":snapshot,"view_path":target,"files":3,"view":view,
         "next_wave":{k:v for k,v in next_plan.items() if k!="shards"},"verified":True,"current_unchanged":True},ensure_ascii=True),flush=True)
    return 0
class Tests(unittest.TestCase):
    def test_required_manifest(self):
        e=[{"path":p,"sha256":"a"*64,"bytes":1} for p in REQUIRED]
        self.assertEqual(set(required_entries({"files":e})),set(REQUIRED))
        with self.assertRaises(ValueError):required_entries({"files":e[:-1]})
        with self.assertRaises(ValueError):required_entries({"files":e+[e[0]]})
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--folder");p.add_argument("--remote",default="gdrive:");p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.folder:p.error("Drive folder required")
    return execute(Drive(a.folder,a.remote))
if __name__=="__main__":raise SystemExit(main())
