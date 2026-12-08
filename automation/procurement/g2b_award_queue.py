"""Plan award queries from verified current notices, avoiding completed queries and stale retries."""
import argparse,csv,datetime as dt,json,re,sqlite3,unittest
from collections import Counter
from contextlib import closing
from pathlib import Path
ID=re.compile(r"^[A-Za-z0-9-]{5,40}$")
KINDS={"service","goods","foreign"}

def latest_jobs(db):
    jobs={}
    with closing(sqlite3.connect(db.resolve().as_uri()+"?mode=ro",uri=True)) as c:
        for (payload,) in c.execute("SELECT payload FROM imports"):
            b=json.loads(payload)
            for j in b["jobs"]:
                k=(j["kind"],j["bid_no"])
                old=jobs.get(k)
                if not old or b["collected_at"]>=old[0]:
                    jobs[k]=(b["collected_at"],j)
    return jobs

def plan(notices,jobs,asof,limit=100,retry_days=14):
    out=[];counts=Counter();seen=set()
    for n in notices:
        k=(n.get("kind"),n.get("bid_no"))
        if n.get("scope_state") not in ("production_evidence","analysis_candidate"):continue
        if k[0] not in KINDS or not ID.fullmatch(k[1] or ""):counts["unsupported_id_or_kind"]+=1;continue
        if k in seen:continue
        seen.add(k)
        try:deadline=dt.date.fromisoformat(n.get("deadline","")[:10])
        except ValueError:counts["unknown_deadline"]+=1;continue
        if deadline>=asof:counts["not_yet_closed"]+=1;continue
        prior=jobs.get(k);reason="never_queried"
        if prior:
            stamp,j=prior
            if j["status"]=="complete" and j.get("count",0)>0:counts["already_has_award"]+=1;continue
            if j["status"]=="complete":
                try:age=(asof-dt.datetime.fromisoformat(stamp).date()).days
                except ValueError:counts["unknown_query_age"]+=1;continue
                if age<retry_days:counts["empty_retry_not_due"]+=1;continue
                # Very old no-result tenders require contract/status investigation instead
                # of unlimited polling of the same endpoint.
                if (asof-deadline).days>365:counts["historic_empty_manual_review"]+=1;continue
                reason="empty_retry_due"
            else:reason="previous_query_error"
        try:budget=int(n.get("budget_krw") or 0)
        except ValueError:budget=0
        out.append({"kind":k[0],"bid_no":k[1],"bid_order":n["bid_order"],"deadline":str(deadline),"reason":reason,"notice_budget_krw":budget})
        counts[reason]+=1
    out.sort(key=lambda r:(r["reason"]!="never_queried",-r["notice_budget_krw"],r["bid_no"]))
    chosen=out[:limit]
    return {"as_of":str(asof),"eligible":len(out),"selected":len(chosen),"reasons":dict(counts),"jobs":chosen,
        "limitations":"No result is not evidence of failed tender. This queue does not perform API calls. Award retrieval does not establish final contracts."}
class Tests(unittest.TestCase):
    def n(self,**kw):
        return {"kind":"service","bid_no":"R25BK01200314","bid_order":"000","scope_state":"production_evidence","deadline":"2026-11-01","budget_krw":"100",**kw}
    def test_no_duplicate(self):
        n=self.n()
        self.assertEqual(plan([n,n],{},dt.date(2026,12,9))["eligible"],1)
    def test_existing(self):
        n=self.n();j={("service",n["bid_no"]):("2026-12-08T00:00:00+00:00",{"status":"complete","count":1})}
        self.assertEqual(plan([n],j,dt.date(2026,12,9))["eligible"],0)
        j[("service",n["bid_no"])][1]["count"]=0
        self.assertEqual(plan([n],j,dt.date(2026,12,9))["eligible"],0)
        self.assertEqual(plan([n],j,dt.date(2026,12,23))["eligible"],1)
    def test_deadline(self):
        self.assertEqual(plan([self.n(deadline="")],{},dt.date(2026,12,9))["eligible"],0)
        self.assertEqual(plan([self.n(deadline="2026-12-09")],{},dt.date(2026,12,9))["eligible"],0)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--as-of",type=dt.date.fromisoformat);p.add_argument("--limit",type=int,default=150);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work or not a.as_of or not 1<=a.limit<=300:p.error("verified work, as-of and bounded limit required")
    with (a.work/"analysis/scope/scope_notice_review.csv").open(encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
    result=plan(rows,latest_jobs(a.work/"awards/awards.sqlite"),a.as_of,a.limit)
    out=a.work/"analysis/batch_plan/award_queue.json";out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="jobs"},ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
