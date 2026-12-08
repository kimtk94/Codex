"""Exact-plan collector. Separate validation, dry-run and explicitly dated live execution.
Never expands a query by combining independent time windows or terms.
"""
import argparse,datetime as dt,hashlib,json,os,re,sys,unittest
from contextlib import closing
from pathlib import Path
from g2b_coverage import BASELINE,EXTENDED,days
from g2b_collector import Client,ApiError,connect,run_job,export_candidates

GROUPS={"historical":("service",set(BASELINE)),"expanded":("service",set(EXTENDED)),"goods":("goods",set(BASELINE))}
MAX_CALLS=800
def validate(p):
    if p.get("schema")!=1 or p.get("planning_only") is not True:raise ValueError("unsupported plan")
    end=dt.date.fromisoformat(p["through"])
    if end.year<2026:raise ValueError("unexpected coverage end")
    ids=set();occupied=set();queries=0;total=0
    shards=p["shards"]
    if not 1<=len(shards)<=80:raise ValueError("invalid shard count")
    for s in shards:
        group=s["group"];kind,terms=GROUPS[group]
        name=s["id"]
        if not re.fullmatch(group+r"-\d{2}",name) or name in ids:raise ValueError("invalid shard id")
        ids.add(name);jobs=s["jobs"];cap=s["max_calls"]
        if type(cap)!=int or not 1<=len(jobs)<=60 or not len(jobs)<=cap<=80 or s["min_requests"]!=len(jobs):raise ValueError("invalid shard cap")
        queries+=len(jobs);total+=cap
        for j in jobs:
            if j["kind"]!=kind or j["term"] not in terms:raise ValueError("unexpected kind or term")
            a,b=map(dt.date.fromisoformat,(j["start"],j["end"]))
            if not dt.date(2021,1,1)<=a<=b<=end or (b-a).days>6:raise ValueError("invalid interval")
            if group=="historical" and b>=dt.date(2026,1,1):raise ValueError("historical group date")
            if group!="historical" and a<dt.date(2026,1,1):raise ValueError("modern group date")
            for day in days(a,b):
                k=(kind,j["term"],day)
                if k in occupied:raise ValueError("duplicate coverage")
                occupied.add(k)
    if type(p["requested_cap"])!=int or not total<=p["requested_cap"]<=MAX_CALLS or total!=p["call_limit"] or queries!=p["planned_jobs"] or len(shards)!=p["shard_count"]:raise ValueError("plan totals mismatch")
    return {"shards":len(shards),"planned_jobs":queries,"call_limit":total,"date_term_units":len(occupied)}

def read_plan(path,expected):
    if path.stat().st_size>2_000_000 or not re.fullmatch(r"[0-9a-f]{64}",expected):raise ValueError("plan file or digest")
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected:raise ValueError("plan digest mismatch")
    p=json.loads(raw);validate(p);return p

def collect(s,out,client):
    out.mkdir(parents=True,exist_ok=True)
    completed=skipped=failed=0
    with closing(connect(out/"notices.sqlite")) as db:
        for j in s["jobs"]:
            if client.calls>=client.max_calls:break
            try:
                fresh,_=run_job(db,client,j["kind"],j["term"],dt.date.fromisoformat(j["start"]),dt.date.fromisoformat(j["end"]))
                completed+=int(fresh);skipped+=int(not fresh)
            except ApiError as e:
                failed+=1
                print("Job stopped: "+str(e),file=sys.stderr)
                break
        n=export_candidates(db,out/"candidates.csv")
    report={"planned_jobs":len(s["jobs"]),"completed_this_run":completed,"skipped_complete":skipped,"failed":failed,"requests":client.calls,"remaining_this_plan":len(s["jobs"])-completed-skipped,"exported_candidate_versions":n}
    print(json.dumps(report),flush=True)
    return report

class Tests(unittest.TestCase):
    def fixture(self):
        return {"schema":1,"through":"2026-12-08","planning_only":True,"planned_jobs":2,"call_limit":4,"requested_cap":10,"shard_count":1,
          "shards":[{"group":"historical","id":"historical-01","min_requests":2,"max_calls":4,
             "jobs":[{"kind":"service","term":BASELINE[0],"start":"2025-02-01","end":"2025-02-07"},
                     {"kind":"service","term":BASELINE[1],"start":"2025-02-04","end":"2025-02-04"}]}]}
    def test_exact_plan(self):
        self.assertEqual(validate(self.fixture()),{"shards":1,"planned_jobs":2,"call_limit":4,"date_term_units":8})
    def test_duplicate(self):
        p=self.fixture();p["shards"][0]["jobs"][1]["term"]=BASELINE[0]
        with self.assertRaises(ValueError):validate(p)
    def test_cap(self):
        p=self.fixture();p["call_limit"]=3
        with self.assertRaises(ValueError):validate(p)
    def test_digest(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"plan.json";p.write_text(json.dumps(self.fixture()),encoding="utf-8")
            self.assertEqual(read_plan(p,hashlib.sha256(p.read_bytes()).hexdigest())["planned_jobs"],2)
            with self.assertRaises(ValueError):read_plan(p,"a"*64)
    def test_synthetic_execution(self):
        import tempfile
        class Fake:
            calls=0;max_calls=4
            def __call__(self,url,params):
                self.calls+=1
                return 1,[{"bidNtceNo":"SYNTH-1","bidNtceOrd":"000","bidNtceNm":"synthetic sequencing"}]
        with tempfile.TemporaryDirectory() as d:
            r=collect(self.fixture()["shards"][0],Path(d),Fake())
            self.assertEqual((r["completed_this_run"],r["requests"],r["exported_candidate_versions"]),(2,2,1))

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--plan-file",type=Path);a.add_argument("--sha256");a.add_argument("--shard")
    a.add_argument("--out",type=Path);a.add_argument("--execute-date",type=dt.date.fromisoformat);a.add_argument("--self-test",action="store_true");x=a.parse_args()
    if x.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not x.plan_file or not x.sha256:a.error("plan and digest required")
    p=read_plan(x.plan_file,x.sha256);report=validate(p)
    if not x.execute_date:
        print(json.dumps({**report,"mode":"validation_only"}));return 0
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    if x.execute_date!=today or dt.date.fromisoformat(p["through"])>=today:a.error("live execution date or coverage cut-off mismatch")
    shard=next((s for s in p["shards"] if s["id"]==x.shard),None)
    if not shard or not x.out or x.out.exists():a.error("known shard and new output directory required")
    secret=os.getenv("G2B_API_KEY")
    if not secret:a.error("API authentication unavailable")
    result=collect(shard,x.out,Client(secret,shard["max_calls"]))
    return 2 if result["failed"] or result["remaining_this_plan"] else 0
if __name__=="__main__":raise SystemExit(main())
