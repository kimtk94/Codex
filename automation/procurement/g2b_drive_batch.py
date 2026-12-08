"""Serial Drive publication of independently executed procurement batches.
A temporary workspace is retained only if processing or publication fails.
"""
import argparse,datetime as dt,json,os,re,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from g2b_drive_store import Drive,sha,verify_local
from g2b_batch_receive import receive
from g2b_award_receive import receive as receive_award

ENGINE=Path(__file__).resolve().parent
def script(name,*args):
    raw=subprocess.check_output([sys.executable,str(ENGINE/name),*map(str,args)],encoding="utf-8")
    return json.loads(raw.strip().splitlines()[-1])
def require_temp(work):
    temp=Path(tempfile.gettempdir()).resolve()
    if work.parent.resolve()!=temp or not re.fullmatch(r"g2b-batch-[0-9a-f]{32}",work.name):
        raise ValueError("working directory must be an explicitly named disposable batch directory")
    if work.is_symlink():raise ValueError("symlink workspace rejected")
def execute(work,drive,run_ids,key_dir,attachment_limit,through,quota_runs=(),award_runs=(),adapter_python=None):
    require_temp(work)
    base=drive.current()
    # Only an unmodified verified starting workspace may be used.
    if work.exists():
        if sha(work/"MANIFEST.json")!=base["manifest_sha256"]:raise ValueError("stale or incorrect working snapshot")
        verify_local(work)
    else:
        pulled=drive.pull(work)
        if pulled!=base:raise ValueError("snapshot changed during pull")
    result={"starting_snapshot":base["snapshot"],"imports":[]}
    for run in run_ids:
        item=receive(run,work,key_dir,ENGINE)
        result["imports"].append(item)
        if item["pending"] or item["blocked"]:raise ValueError("collection artifacts not ready")
    result["market"]=script("g2b_market_analysis.py","--db",work/"data/procurement.sqlite","--out",work/"analysis")
    result["award_imports"]=[]
    for run in award_runs:
        item=receive_award(run,work,key_dir,ENGINE)
        result["award_imports"].append(item)
        if item["pending"] or item["blocked"]:raise ValueError("award artifacts not ready")
    result["award"]=script("g2b_award.py","--rebuild-review","--notices",work/"analysis/notice_review.csv","--out",work/"awards")
    result["scope"]=script("g2b_scope_audit.py","--notices",work/"analysis/notice_review.csv","--awards",work/"awards/award_review.csv","--out",work/"analysis/scope")
    result["intelligence"]=script("g2b_intelligence.py","--notices",work/"analysis/scope/scope_notice_review.csv","--awards",work/"analysis/scope/scope_award_review.csv","--evidence",work/"analysis/verified_specs.json","--attachments",work/"attachments","--out",work/"analysis/intelligence")
    result["coverage"]=script("g2b_coverage.py","--db",work/"data/procurement.sqlite","--start","2021-01-01","--end",through,"--kind","service","--scope","baseline","--max-jobs",600,"--output",work/"data/backfill-baseline.json")
    script("g2b_coverage.py","--db",work/"data/procurement.sqlite","--start","2021-01-01","--end","2025-12-31","--kind","service","--scope","baseline","--max-jobs",600,"--output",work/"data/backfill-2021-2025.json")
    result["plan"]=script("g2b_batch_plan.py","--work",work,"--end",min(through,dt.date(2026,12,31)),"--attachment-limit",max(10,attachment_limit))
    if attachment_limit:
        result["attachments"]=script("g2b_attachment_download.py","--inventory",work/"analysis/batch_plan/priority_attachments.csv","--out",work/"attachments","--limit",attachment_limit,"--max-mib",20,"--preserve-order")
        result["plan_after_download"]=script("g2b_batch_plan.py","--work",work,"--end",min(through,dt.date(2026,12,31)),"--attachment-limit",max(10,attachment_limit))
    spec_args=["--work",work]
    if adapter_python:spec_args+=["--adapter-python",adapter_python]
    result["spec_candidates"]=script("g2b_spec_candidates.py",*spec_args)
    result["spec_review"]=script("g2b_spec_review.py","--work",work)
    result["award_queue"]=script("g2b_award_queue.py","--work",work,"--as-of",dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
    result["opportunities"]=script("g2b_opportunity.py","--work",work,"--as-of",dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date())
    result["commercial_review"]=script("g2b_commercial_review.py","--work",work)
    if quota_runs:
        args=["--date",dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date(),"--out",work/"analysis/batch_plan/quota.json"]
        for rid in quota_runs:args+=["--run",rid]
        result["quota"]=script("g2b_quota.py",*args)
    result["dashboard"]=script("g2b_dashboard.py","--work",work)
    result["dashboard_view"]=script("g2b_dashboard_view.py","--work",work)
    result["next_wave_plan"]=script("g2b_next_wave_plan.py","--work",work,"--through-date",min(through,dt.date(2026,12,31)))
    # No business identifiers or raw rows written to the console.
    compact={k:v for k,v in result.items() if k in ("starting_snapshot","imports","plan","plan_after_download","attachments","coverage","spec_candidates","opportunities","quota","commercial_review","award_imports","award_queue","spec_review","dashboard","dashboard_view","next_wave_plan")}
    compact["market"]={k:result["market"].get(k) for k in ("raw_versions","distinct_notices","attachment_links")}
    compact["award"]={k:result["award"].get(k) for k in ("returned_award_rows","exact_notice_matches","complete_jobs")}
    compact["intelligence"]={k:result["intelligence"].get(k) for k in ("profiles","award_krw","repeat_title_groups","primary_services")}
    (work/"analysis/batch_plan/execution_summary.json").write_text(json.dumps(compact,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"stage":"analysis_complete",**compact},ensure_ascii=True),flush=True)
    published=drive.publish(work,base["snapshot"])
    if drive.current()!=published:raise ValueError("publication readback mismatch")
    # Remove only the verified disposable workspace created for this batch.
    shutil.rmtree(work)
    print(json.dumps({"stage":"published","pointer":published,"temporary_workspace_removed":not work.exists()},ensure_ascii=True),flush=True)
    return 0
class Tests(unittest.TestCase):
    def test_guard(self):
        with self.assertRaises(ValueError):require_temp(Path(tempfile.gettempdir())/"not-a-batch")
        require_temp(Path(tempfile.gettempdir())/("g2b-batch-"+"a"*32))
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path);p.add_argument("--folder",default=os.getenv("G2B_DRIVE_FOLDER_ID"))
    p.add_argument("--remote",default="gdrive:");p.add_argument("--key-dir",type=Path)
    p.add_argument("--run",type=int,action="append",default=[]);p.add_argument("--attachments",type=int,default=0)
    p.add_argument("--award-run",type=int,action="append",default=[])
    p.add_argument("--adapter-python",type=Path)
    p.add_argument("--quota-run",type=int,action="append",default=[])
    p.add_argument("--through-date",type=dt.date.fromisoformat,default=(dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()-dt.timedelta(days=1)))
    p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not all((a.work,a.folder,a.key_dir)) or not 0<=a.attachments<=30:p.error("work, folder, key-dir and bounded attachment limit required")
    return execute(a.work,Drive(a.folder,a.remote),a.run,a.key_dir,a.attachments,a.through_date,a.quota_run,a.award_run,a.adapter_python)
if __name__=="__main__":raise SystemExit(main())
