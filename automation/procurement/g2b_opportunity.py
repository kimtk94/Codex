"""Rank procurement review opportunities; never infer territory or confirmed sales from titles."""
import argparse,csv,datetime as dt,json,re,unicodedata,unittest
from pathlib import Path
from collections import Counter,defaultdict
from g2b_intelligence import category,recurring_title,key,evidence_map

def norm(s):return re.sub(r"[^\w가-힣]","",unicodedata.normalize("NFKC",str(s or "")).casefold())
def integer(x):
    try:return int(x)
    except (ValueError,TypeError):return 0
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def write(p,rows,fields):
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for row in rows:w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")) else v) for k,v in row.items()})

def rank_notices(notices,awards,evidence,as_of):
    award_keys={key(a) for a in awards if integer(a.get("award_krw"))>0}
    repeat=defaultdict(set)
    for n in notices:
        title=recurring_title(n["title"])
        if n["scope_state"] in ("production_evidence","analysis_candidate") and title:
            repeat[(n.get("agency_code") or n["agency"],title)].add(n.get("notice_date","")[:4])
    output=[]
    for n in notices:
        if n["scope_state"] not in ("production_evidence","analysis_candidate"):continue
        ev=evidence.get(key(n)); tech,basis=category(n,ev)
        customer=norm(n.get("agency"))
        text=norm(n["title"])
        exclude=(n.get("sales_exclusion")=="excluded_customer" or "국립암센터" in customer or "서울아산병원" in customer)
        # Asan exclusion is user-territory only, not a national market exclusion.
        exclusion=("national_cancer_center" if "국립암센터" in customer or n.get("sales_exclusion")=="excluded_customer" else "outside_user_territory" if "서울아산병원" in customer else "")
        noncore=tech in ("sanger_oligo","sanger_oligo_review","genotyping_array") or any(t in text for t in ("atacseq","targetedsequencing","타겟시퀀싱","표적시퀀싱"))
        years=repeat.get((n.get("agency_code") or n["agency"],recurring_title(n["title"])),set())
        try:deadline=dt.date.fromisoformat(n.get("deadline","")[:10])
        except ValueError:deadline=None
        state="unknown_deadline" if deadline is None else "open_or_due_today" if deadline>=as_of else "historical"
        if key(n) in award_keys:state="award_observed"
        budget=integer(n.get("budget_krw"))
        # Scores prioritize review only; do not predict probability of award.
        score=(30 if state=="open_or_due_today" else 10 if state=="historical" else 5)
        score+=20 if basis=="document_review" else 0
        score+=15 if len(years)>=2 else 0
        score+=15 if tech in ("spatial","spatial_single_cell_combined","single_cell_nucleus","proteomics","metabolomics","long_read","long_read_multiomics","proteome_metabolome_combined","proteome_metabolome_immune_combined") else 0
        score+=15 if budget>=100_000_000 and n.get("budget_review")=="notice_budget" else 5 if budget>=10_000_000 and n.get("budget_review")=="notice_budget" else 0
        if exclude:review="excluded_from_user_sales"
        elif noncore:review="outside_core_service_review"
        elif n.get("budget_review") in ("unit_or_placeholder","review_duplicate"):review="amount_or_duplicate_review"
        else:review="territory_confirmation_required"
        if exclude or noncore:score=0
        output.append({"bid_no":n["bid_no"],"bid_order":n["bid_order"],"agency":n["agency"],"title":n["title"],"technology":tech,"classification_basis":basis,"review_status":review,
             "exclusion_reason":exclusion,"territory":"unassigned","notice_stage":state,"deadline":n.get("deadline",""),"notice_budget_krw":budget,"budget_review":n.get("budget_review",""),
             "repeat_years":len({y for y in years if y.isdigit()}),"review_score":score,"source_url":n.get("source_url","")})
    return sorted(output,key=lambda r:(-r["review_score"],r["agency"],r["bid_no"]))

class Tests(unittest.TestCase):
    def n(self,agency="A",title="유전체 정보 생산",**kw):
        return {"bid_no":"a","bid_order":"0","agency":agency,"title":title,"scope_state":"production_evidence","tags":"genome","notice_date":"2026-12-01","deadline":"2026-12-20","budget_review":"notice_budget","budget_krw":"100000000",**kw}
    def test_no_inferred_territory(self):
        r=rank_notices([self.n()],[],{},dt.date(2026,12,8))[0]
        self.assertEqual(r["territory"],"unassigned")
        self.assertEqual(r["notice_stage"],"open_or_due_today")
    def test_exclusion(self):
        for agency in ("서울아산병원","국립암센터"):
            self.assertEqual(rank_notices([self.n(agency)],[],{},dt.date(2026,12,8))[0]["review_status"],"excluded_from_user_sales")
    def test_award_not_active(self):
        n=self.n()
        r=rank_notices([n],[{"bid_no":"a","bid_order":"000","award_krw":"1"}],{},dt.date(2026,12,8))[0]
        self.assertEqual(r["notice_stage"],"award_observed")
    def test_noncore(self):
        n=self.n(title="ATAC-seq 분석")
        self.assertEqual(rank_notices([n],[],{},dt.date(2026,12,8))[0]["review_status"],"outside_core_service_review")
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--as-of",type=dt.date.fromisoformat);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work or not a.as_of:p.error("work and as-of required")
    w=a.work;out=w/"analysis"/"opportunities";out.mkdir(parents=True,exist_ok=True)
    n=read(w/"analysis/scope/scope_notice_review.csv");aw=read(w/"analysis/scope/scope_award_review.csv")
    ev=evidence_map(w/"analysis/verified_specs.json",w/"attachments")
    rows=rank_notices(n,aw,ev,a.as_of)
    if rows:write(out/"review_queue.csv",rows,list(rows[0]))
    report={"notices":len(rows),"review_status":dict(Counter(r["review_status"] for r in rows)),"notice_stage":dict(Counter(r["notice_stage"] for r in rows)),"high_priority":sum(r["review_score"]>=60 for r in rows),"limitations":"All territories unassigned; scores are review priorities, not sales probability. Market rows preserved even when excluded from sales. Deadline-only status not live verified."}
    (out/"summary.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report));return 0
if __name__=="__main__":raise SystemExit(main())
