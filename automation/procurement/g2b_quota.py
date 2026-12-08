"""Conservative API usage accountant from trusted, explicitly enumerated run logs."""
import argparse,datetime as dt,json,re,subprocess,unittest
from pathlib import Path

REPO="kimtk94/Codex"
BRANCH="feature/g2b-procurement-engine-20261208"
PATHS={
 "g2b-procurement-first-batch.yml","g2b-procurement-2026-backfill.yml",
 "g2b-procurement-2025-pilot.yml","g2b-procurement-2025-nov.yml",
 "g2b-procurement-wave-20261208.yml","g2b-procurement-wave-20261209.yml","g2b-procurement-wave-20261209b.yml","g2b-procurement-coverage-probe.yml",
 "g2b-procurement-smoke.yml", "g2b-award-wave-20261209.yml", "g2b-procurement-exact-canary-20261209.yml"
}
def gh(*args):
    return subprocess.check_output(["gh",*map(str,args)],encoding="utf-8",errors="strict")
def meta(path):return json.loads(gh("api",path))
def summary(log):
    rows=[]
    for line in log.splitlines():
        if not re.search(r'"requests"\s*:\s*\d+',line):continue
        m=re.search(r"\{.*\}",line)
        if not m:continue
        try:x=json.loads(m.group())
        except ValueError:continue
        if isinstance(x.get("requests"),int) and not isinstance(x["requests"],bool) and x["requests"]>=0:
            rows.append(x["requests"])
    if len(rows)!=1:raise ValueError("missing or ambiguous request accounting")
    return rows[0]
def accounting(rows,cap,reserve):
    if not 0<=reserve<cap:raise ValueError("invalid quota")
    observed=sum(x["requests"] for x in rows if x["status"]=="observed")
    unknown=[x["job_id"] for x in rows if x["status"]!="observed"]
    remaining=max(0,cap-reserve-observed)
    return {"observed_calls":observed,"unknown_jobs":unknown,"nominal_cap":cap,"reserve":reserve,"additional_cap":0 if unknown else remaining,"limitations":"Counts only enumerated trusted GitHub runs. External calls and portal reset behavior are not verified. This is not a provider quota balance."}
def scan(ids,day,cap,reserve):
    rows=[];seen=set()
    for rid in ids:
        m=meta(f"repos/{REPO}/actions/runs/{rid}")
        path=m.get("path","").split("@")[0]
        if path.removeprefix(".github/workflows/") not in PATHS or m.get("head_branch")!=BRANCH or m.get("head_repository",{}).get("full_name")!=REPO or m.get("event")!="push":raise ValueError("untrusted run")
        jobs=meta(f"repos/{REPO}/actions/runs/{rid}/jobs?per_page=100")
        if jobs["total_count"]!=len(jobs["jobs"]):raise ValueError("jobs truncated")
        for j in jobs["jobs"]:
            if (path.endswith("g2b-procurement-wave-20261209b.yml") or path.endswith("g2b-procurement-exact-canary-20261209.yml")) and j["name"]=="quota-check":continue
            if j["id"] in seen:continue
            seen.add(j["id"])
            row={"run_id":rid,"job_id":j["id"],"name":j["name"]}
            start=j.get("started_at")
            stop=j.get("completed_at")
            if not start or not stop:
                rows.append({**row,"status":"unknown_running","requests":0});continue
            dates=[dt.datetime.fromisoformat(v.replace("Z","+00:00")).astimezone(dt.timezone(dt.timedelta(hours=9))).date() for v in (start,stop)]
            if day<min(dates) or day>max(dates):continue
            if dates[0]!=dates[1]:
                rows.append({**row,"status":"unknown_cross_day","requests":0});continue
            try:
                count=summary(gh("api","--allow-escape-sequences",f"repos/{REPO}/actions/jobs/{j['id']}/logs"))
                rows.append({**row,"status":"observed","requests":count})
            except (ValueError,subprocess.CalledProcessError):
                rows.append({**row,"status":"unknown_log","requests":0})
    return {"date":str(day),"jobs":rows,**accounting(rows,cap,reserve)}
class Tests(unittest.TestCase):
    def test_summary(self):
        self.assertEqual(summary('time {"requests": 14, "failed": 0}'),14)
        with self.assertRaises(ValueError):summary('{"requests": 14}\n{"requests": 2}')
    def test_reserve(self):
        self.assertEqual(accounting([{"status":"observed","job_id":1,"requests":905}],1000,100)["additional_cap"],0)
    def test_unknown(self):
        self.assertEqual(accounting([{"status":"unknown_log","job_id":1,"requests":0}],1000,100)["additional_cap"],0)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--run",type=int,action="append",default=[]);p.add_argument("--date",type=dt.date.fromisoformat);p.add_argument("--cap",type=int,default=1000);p.add_argument("--reserve",type=int,default=100);p.add_argument("--out",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.run or not a.date or not a.out:p.error("explicit run IDs, date and output required")
    r=scan(a.run,a.date,a.cap,a.reserve);a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in r.items() if k!="jobs"}));return 0
if __name__=="__main__":raise SystemExit(main())
