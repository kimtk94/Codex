"""Drive dashboard data feed with cross-module reconciliation. Read-only input, no publication of raw data."""
import argparse,csv,datetime as dt,json,re,unittest
from collections import Counter,defaultdict
from pathlib import Path
def load(p):return json.loads(p.read_text(encoding="utf-8"))
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def save(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")
def csvout(p,rows,fields):
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for r in rows:w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in r.items()})
def check(ok,label):
    if not ok:raise ValueError("dashboard reconciliation: "+label)
def reconcile(m,a,s,i,c,o,coverage,doc,review):
    check(m["distinct_notices"]==s["notice_count"],"notice count")
    check(s["screened_award_lots"]==i["profiles"]==c["award_price_review"],"award count")
    check(s["screened_award_krw"]==i["award_krw"]==c["gross_award_krw"],"award amount")
    check(sum(c["price_states"].values())==i["profiles"],"price states")
    check(sum(o["review_status"].values())==o["notices"],"opportunity states")
    check(sum(v["completed_date_term_units"] for v in coverage["annual_coverage"])==coverage["completed_date_term_units"],"coverage completed")
    check(sum(v["target_date_term_units"] for v in coverage["annual_coverage"])==coverage["target_date_term_units"],"coverage target")
    check(doc["documents"]==review["documents"],"document count")
    check(review["auto_approved"]==0,"automatic evidence approval forbidden")
    check(a["exact_notice_matches"]<=a["returned_award_rows"],"exact joins")
    return 10
def rollup(profiles,field):
    by=defaultdict(lambda:{"award_lots":0,"gross_award_krw":0,"flagged_lots":0,"flagged_krw":0})
    for p in profiles:
        r=by[p.get(field) or "unknown"]
        val=int(p["award_krw"]);check(val>0,"nonpositive award")
        r["award_lots"]+=1;r["gross_award_krw"]+=val
        if str(p.get("duplicate_review","")).lower()=="true" or p.get("budget_review")=="unit_or_placeholder":
            r["flagged_lots"]+=1;r["flagged_krw"]+=val
    out=[{"group":k,**v} for k,v in by.items()]
    check(sum(v["award_lots"] for v in out)==len(profiles),"rollup count")
    check(sum(v["gross_award_krw"] for v in out)==sum(int(p["award_krw"]) for p in profiles),"rollup amount")
    return sorted(out,key=lambda x:(-x["gross_award_krw"],x["group"]))
def make(work):
    out=work/"analysis/dashboard";out.mkdir(parents=True,exist_ok=True)
    def l(p):return load(work/p)
    m=l("analysis/market_snapshot.json");a=l("awards/award_summary.json");s=l("analysis/scope/scope_summary.json")
    i=l("analysis/intelligence/intelligence_summary.json");c=l("analysis/commercial_review/summary.json");o=l("analysis/opportunities/summary.json")
    cov=l("data/backfill-baseline.json");doc=l("analysis/spec_candidates/summary.json");rv=l("analysis/spec_review/summary.json")
    q=l("analysis/batch_plan/award_queue.json");plan=l("analysis/batch_plan/batch_summary.json")
    n=reconcile(m,a,s,i,c,o,cov,doc,rv)
    p=read(work/"analysis/intelligence/award_profiles.csv")
    check(len(p)==i["profiles"],"profile file count");check(sum(int(x["award_krw"]) for x in p)==i["award_krw"],"profile file amount")
    for field in ("company","agency","primary_service"):
        rr=rollup(p,field)
        csvout(out/(field+"_awards.csv"),rr,["group","award_lots","gross_award_krw","flagged_lots","flagged_krw"])
    annual=cov["annual_coverage"]
    csvout(out/"annual_coverage.csv",annual,list(annual[0]))
    metrics={
      "as_of":str(dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()),
      "notice_versions":m["raw_versions"],"distinct_notices":m["distinct_notices"],"attachment_links":m["attachment_links"],
      "award_queries":a["complete_jobs"],"returned_award_rows":a["returned_award_rows"],"exact_award_matches":a["exact_notice_matches"],
      "screened_award_lots":i["profiles"],"gross_screened_award_krw":i["award_krw"],"flagged_award_krw":c["flagged_award_krw"],
      "price_review_states":c["price_states"],"historical_similarity_pairs":c["historical_similarity_pairs"],
      "opportunity_review":o["review_status"],"opportunity_stage":o["notice_stage"],
      "documents_processed":doc["documents"],"document_states":doc["states"],"spec_review":rv,
      "award_queue_eligible":q["eligible"],"annual_coverage":annual,"remaining_query_plan":{k:plan[k] for k in ("historical","expanded_2026","goods_2026")},
      "reconciliation_checks":n+8,
      "limitations":["Only collected notices and returned award records are represented.","Notice budgets and award amounts are not contract values.","Flagged awards are not resolved duplicates.","No territory inferred; sales exclusions do not remove national market records.","Text candidates need source review; no automatic approval."]}
    save(out/"dashboard.json",metrics)
    return {k:metrics[k] for k in ("distinct_notices","returned_award_rows","screened_award_lots","gross_screened_award_krw","documents_processed","award_queue_eligible","reconciliation_checks")}
class Tests(unittest.TestCase):
    def test_rollup(self):
        p=[{"company":"A","award_krw":"10"},{"company":"A","award_krw":"20","duplicate_review":"True"},{"company":"B","award_krw":"3","budget_review":"unit_or_placeholder"}]
        r=rollup(p,"company")
        self.assertEqual(r[0]["gross_award_krw"],30);self.assertEqual(r[0]["flagged_krw"],20)
        self.assertEqual(sum(x["flagged_lots"] for x in r),2)
    def test_reconcile_rejects_count_mismatch(self):
        with self.assertRaisesRegex(ValueError,"notice count"):reconcile({"distinct_notices":2},{},{"notice_count":1},{},{},{},{},{},{})
    def test_reconcile(self):
        self.assertEqual(reconcile({"distinct_notices":1},{"returned_award_rows":1,"exact_notice_matches":1},{"notice_count":1,"screened_award_lots":1,"screened_award_krw":100},{"profiles":1,"award_krw":100},{"award_price_review":1,"gross_award_krw":100,"price_states":{"missing":1}},{"notices":1,"review_status":{"pending":1}},{"annual_coverage":[{"completed_date_term_units":1,"target_date_term_units":2}],"completed_date_term_units":1,"target_date_term_units":2},{"documents":1},{"documents":1,"auto_approved":0}),10)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work:p.error("verified workspace required")
    print(json.dumps(make(a.work),ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
