"""Evidence-gated commercial review. No inferred per-sample price or predicted future tender."""
import argparse,csv,datetime as dt,json,re,unittest
from pathlib import Path
from collections import Counter,defaultdict
from decimal import Decimal,InvalidOperation
from g2b_intelligence import key,recurring_title,evidence_map,category

def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def write(p,rows,fields):
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader()
        for r in rows:w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")) else v) for k,v in r.items()})
def dump(p,x):p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")
def positive(x):
    try:
        v=Decimal(str(x).replace(",",""))
        return v if v.is_finite() and v>0 else None
    except (InvalidOperation,ValueError,TypeError):return None
def boolstr(x):return str(x).lower()=="true"
def price_status(a,e):
    # A source-supported sample quantity alone is insufficient. Mixed assay budgets,
    # participant counts, minimum quantities and ambiguous award lots are not quotes.
    if a.get("budget_review")=="unit_or_placeholder":return "amount_basis_unresolved",None
    if boolstr(a.get("duplicate_review")):return "duplicate_review",None
    if not e:return "specification_missing",None
    if not positive(e.get("quantity")):return "quantity_unverified",None
    if e.get("quantity_unit") not in ("samples","specimens","libraries"):
        return "denominator_not_exact_service_units",None
    if e.get("quantity_exact") is not True or e.get("single_service_scope") is not True or e.get("award_scope_match") is not True:
        return "scope_or_quantity_review",None
    if not e.get("unit_price_review_pages"):return "review_evidence_missing",None
    amount=positive(a.get("award_krw"))
    if amount is None:return "award_amount_unverified",None
    return "award_equivalent_per_unit_not_contract_price",str((amount/positive(e["quantity"])).quantize(Decimal("0.01")))
def grams(s):
    return {s[i:i+2] for i in range(max(0,len(s)-1))}
def similarity(a,b):
    x,y=grams(a),grams(b)
    return len(x&y)/len(x|y) if x and y else 0.0
def repeat_pairs(notices):
    groups=defaultdict(list);out=[]
    for n in notices:
        if n.get("scope_state") not in ("production_evidence","analysis_candidate"):continue
        title=recurring_title(n["title"]);year=n.get("notice_date","")[:4];agency=n.get("agency_code") or n.get("agency")
        if not title or not agency or not re.fullmatch(r"20\d{2}",year):continue
        groups[agency].append((n,title,year,category(n)[0]))
    for group in groups.values():
        if len(group)>500:raise ValueError("agency comparison cap exceeded")
        for i,(a,ta,ya,ca) in enumerate(group):
            for b,tb,yb,cb in group[i+1:]:
                if ya==yb or ca!=cb or ca in ("unresolved","sequencing_unresolved"):continue
                score=similarity(ta,tb)
                if score<0.70:continue
                old,new=(a,b) if ya<yb else (b,a)
                out.append({"agency":new["agency"],"older_bid":old["bid_no"],"newer_bid":new["bid_no"],"older_title":old["title"],"newer_title":new["title"],"older_date":old["notice_date"],"newer_date":new["notice_date"],"technology":ca,"title_similarity":round(score,3),"review_state":"historical_similarity_only","source_url":new.get("source_url","")})
    return sorted(out,key=lambda r:(-r["title_similarity"],r["agency"],r["newer_bid"]))
def portfolio(profiles):
    by=defaultdict(lambda:{"lots":0,"gross_award_krw":0,"flagged_lots":0,"flagged_krw":0,"agencies":set()})
    for a in profiles:
        amt=int(a["award_krw"]);r=by[(a["company"],a["primary_service"])]
        r["lots"]+=1;r["gross_award_krw"]+=amt;r["agencies"].add(a["agency"])
        if boolstr(a.get("duplicate_review")) or a.get("budget_review")=="unit_or_placeholder":
            r["flagged_lots"]+=1;r["flagged_krw"]+=amt
    rows=[]
    for (company,tech),r in by.items():
        rows.append({"company":company,"technology":tech,"lots":r["lots"],"gross_award_krw":r["gross_award_krw"],"flagged_lots":r["flagged_lots"],"flagged_krw":r["flagged_krw"],"agency_count":len(r["agencies"])})
    assert sum(r["gross_award_krw"] for r in rows)==sum(int(a["award_krw"]) for a in profiles)
    return sorted(rows,key=lambda r:-r["gross_award_krw"])
def analyze(work):
    out=work/"analysis"/"commercial_review";out.mkdir(parents=True,exist_ok=True)
    profiles=read(work/"analysis/intelligence/award_profiles.csv");notices=read(work/"analysis/scope/scope_notice_review.csv")
    ev=evidence_map(work/"analysis/verified_specs.json",work/"attachments")
    prices=[]
    for a in profiles:
        e=ev.get(key(a));state,price=price_status(a,e)
        prices.append({"bid_no":a["bid_no"],"bid_order":a["bid_order"],"company":a["company"],"agency":a["agency"],"technology":a["primary_service"],"award_krw":a["award_krw"],"document_quantity":e.get("quantity","") if e else "","document_quantity_unit":e.get("quantity_unit","") if e else "","review_state":state,"award_equivalent_krw_per_unit":price or "","source_sha256":e.get("source_sha256","") if e else "","review_pages":e.get("unit_price_review_pages","") if e else ""})
    pairs=repeat_pairs(notices);vendors=portfolio(profiles)
    write(out/"unit_price_review.csv",prices,list(prices[0]) if prices else ["bid_no"])
    write(out/"repeat_similarity_review.csv",pairs,list(pairs[0]) if pairs else ["agency"])
    write(out/"vendor_portfolio.csv",vendors,list(vendors[0]) if vendors else ["company"])
    report={"award_price_review":len(prices),"price_states":dict(Counter(r["review_state"] for r in prices)),"historical_similarity_pairs":len(pairs),"vendor_technology_cells":len(vendors),"gross_award_krw":sum(r["gross_award_krw"] for r in vendors),"flagged_award_krw":sum(r["flagged_krw"] for r in vendors),"limitations":"Title similarities are review candidates, not confirmed repeated projects. Gross award amounts are not contracts; price estimates require explicit source-reviewed exact unit and scope."}
    dump(out/"summary.json",report);return report
class Tests(unittest.TestCase):
    def test_no_inferred_unit_price(self):
        a={"award_krw":"50000000"}
        self.assertEqual(price_status(a,{"quantity":45,"quantity_unit":"participants"})[0],"denominator_not_exact_service_units")
        self.assertIsNone(price_status(a,{"quantity":100,"quantity_unit":"samples"})[1])
    def test_price_evidence_gate(self):
        e={"quantity":100,"quantity_unit":"samples","quantity_exact":True,"single_service_scope":True,"award_scope_match":True,"unit_price_review_pages":"2-3"}
        self.assertEqual(price_status({"award_krw":"50000000"},e)[1],"500000.00")
        self.assertIsNone(price_status({"award_krw":"50000000","duplicate_review":"True"},e)[1])
    def test_portfolio_conservation(self):
        p=[{"company":"V","primary_service":"genomics","award_krw":"100","agency":"A"},{"company":"V","primary_service":"genomics","award_krw":"200","agency":"B","duplicate_review":"True"}]
        self.assertEqual(portfolio(p)[0]["gross_award_krw"],300)
        self.assertEqual(portfolio(p)[0]["flagged_krw"],200)
    def test_repeat(self):
        n={"agency":"A","scope_state":"production_evidence","tags":"genome","title":"2025년 한국인 유전체 연구를 위한 데이터 생산 (II)","bid_no":"a","notice_date":"2025-11-01"}
        b={**n,"bid_no":"b","title":"2026년 한국인 유전체 연구를 위한 데이터 생산 (III)","notice_date":"2026-11-01"}
        self.assertEqual(len(repeat_pairs([n,b])),1)
        self.assertEqual(len(repeat_pairs([n,{**b,"agency":"B"}])),0)
        self.assertEqual(len(repeat_pairs([{**n,"title":"2025년 유전체 생산"},{**b,"title":"2026년 유전체 생산"}])),0)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work:p.error("verified workspace required")
    print(json.dumps(analyze(a.work),ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
