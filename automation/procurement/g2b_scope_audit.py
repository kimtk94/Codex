"""Conservative second-pass procurement scope audit. Preserves every source record."""
import argparse
import csv
import json
import re
import unicodedata
import unittest
from collections import Counter, defaultdict
from pathlib import Path

def norm(x):
    return re.sub(r"[^\w가-힣]","",unicodedata.normalize("NFKC",str(x or "")).casefold())

def number(x):
    try:
        n=int(str(x).replace(",","").strip())
        return n if n>0 else None
    except (ValueError,TypeError):
        return None

def scope(row):
    title=norm(row.get("title"))
    status=row.get("analysis_state")
    if status in ("cancelled","superseded","excluded_facility"):
        return status,"upstream lifecycle or facility filter"
    if any(x in title for x in ("타당성조사","예비타당성","건물관리","시설관리","시설신규허가","시설검증")):
        return "excluded_nonproduction","feasibility or facility management"
    maintenance=any(x in title for x in ("유지보수","유지관리","정기점검","정기검교정","장비교정"))
    asset=any(x in title for x in ("장비","시스템","분석기","데이터베이스","기기","시설","장치","sequencer"))
    explicit_production=any(x in title for x in ("데이터생산","정보생산","서열생산","시료분석","검체분석","샘플분석","시료시퀀싱"))
    if maintenance and asset:
        if explicit_production:return "review_mixed","possible mixed production and asset maintenance"
        return "excluded_nonproduction","asset maintenance or database operation"
    if any(x in title for x in ("장비임차","장비렌탈","장비유지보수","장비구매","장비수리","분석기구매","분석기임차","분석기유지보수")):
        return "excluded_nonproduction","equipment procurement or rental"
    if any(x in title for x in ("데이터베이스구축","인공지능기반기술구축","재분석","통합품질검증","변이추출지원")):
        return "review_analysis_only","possible secondary-data or IT service"
    if any(x in title for x in ("구매대행","수입정액","시약구매","키트구매","소모품구매")):
        return "review_mixed","possible mixed goods/services"
    if status!="candidate":
        return "review_scope","title-only scope not established"
    if any(x in title for x in ("데이터생산","정보생산","서열생산","시퀀싱생산","시퀀싱","sequencing","염기서열","유전체생산","전사체생산","단백체생산","대사체생산")):
        return "production_evidence","title states sequencing or production"
    return "analysis_candidate","title states analysis; wet-lab production unverified"

def audit(notices,awards):
    titles=defaultdict(list)
    for n in notices:
        if n.get("analysis_state")=="candidate":
            titles[(n.get("agency_code") or n.get("agency"),norm(n.get("title")))].append(n["bid_no"])
    nrows=[]; lookup={}
    for n in notices:
        state,reason=scope(n)
        peers=[x for x in titles.get((n.get("agency_code") or n.get("agency"),norm(n.get("title"))),[]) if x!=n["bid_no"]]
        price=number(n.get("budget_krw"))
        n2={**n,"scope_state":state,"scope_reason":reason,"exact_title_peers":";".join(sorted(peers)),
            "budget_review":("unit_or_placeholder" if price is None or price<=1 or "단가" in n.get("title","") else "review_duplicate" if peers or n.get("same_plan_peers") else "notice_budget")}
        nrows.append(n2)
        lookup[(n["bid_no"],str(n["bid_order"]).lstrip("0") or "0")]=n2
    ar=[];vendor=defaultdict(lambda:{"award_lots":0,"award_krw":0})
    counts=Counter(); amounts=Counter()
    lotcounts=Counter((a["bid_no"],str(a["bid_order"]).lstrip("0") or "0",a.get("bid_class"),a.get("rebid_no")) for a in awards)
    for a in awards:
        key=(a["bid_no"],str(a["bid_order"]).lstrip("0") or "0")
        n=lookup.get(key)
        st=n["scope_state"] if n else "unmatched"
        lot=(*key,a.get("bid_class"),a.get("rebid_no"))
        amt=number(a.get("award_krw"))
        status="ambiguous_lot" if lotcounts[lot]>1 else st
        ar.append({**a,"scope_state":status,"scope_reason":n["scope_reason"] if n else "no exact notice","duplicate_review":bool(n and (n.get("exact_title_peers") or n.get("same_plan_peers"))),"budget_review":n["budget_review"] if n else "unknown"})
        counts[status]+=1
        if amt is not None:amounts[status]+=amt
        if status not in ("production_evidence","analysis_candidate") or amt is None or not a.get("company"):continue
        k=a.get("company_id") or a["company"]; v=vendor[k]
        v["company"]=a["company"];v["award_lots"]+=1;v["award_krw"]+=amt
    budget=Counter()
    for n in nrows:
        v=number(n.get("budget_krw"))
        if v is not None:budget[n["scope_state"]]+=v
    report={"notice_count":len(nrows),"scope_counts":dict(Counter(n["scope_state"] for n in nrows)),
            "scope_notice_budget_krw":dict(budget),"award_scope_counts":dict(counts),"award_scope_amount_krw":dict(amounts),
            "candidate_exact_title_peers":sum(bool(n["exact_title_peers"]) for n in nrows),
            "candidate_budget_review":dict(Counter(n["budget_review"] for n in nrows if n["scope_state"] in ("production_evidence","analysis_candidate"))),
            "screened_award_lots":sum(v["award_lots"] for v in vendor.values()),"screened_award_krw":sum(v["award_krw"] for v in vendor.values()),
            "screened_awardees":len(vendor),"vendors":sorted(vendor.values(),key=lambda x:-x["award_krw"]),
            "limitations":"Conservative title-only screening; actual wet-lab scope, reissues, unit-price bids, consortium allocation and contracts require document review. No duplicate project merging by title alone. Amounts are gross notices or award lots, not market totals."}
    return nrows,ar,report

def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def write(path,rows):
    if not rows:return
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
        for r in rows:
            w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in r.items()})

class Tests(unittest.TestCase):
    def test_nonproduction(self):
        for t in ("유전체분석센터 건립 타당성조사","DNA서열분석기 장비 임차"):
            self.assertEqual(scope({"title":t,"analysis_state":"candidate"})[0],"excluded_nonproduction")
    def test_maintenance(self):
        for title in ("차세대염기서열분석장비 정기 유지보수","단백체 질량분석 시스템 유지보수","마이크로바이옴 데이터베이스 및 분석시스템 운영 유지관리","대사체 분석용 질량분석기 유지보수"):
            self.assertEqual(scope({"title":title,"analysis_state":"candidate"})[0],"excluded_nonproduction")
        self.assertEqual(scope({"title":"시료분석 및 장비 유지보수","analysis_state":"candidate"})[0],"review_mixed")
    def test_mixed(self):
        self.assertEqual(scope({"title":"유전체 분석 및 수입정액 구매 대행","analysis_state":"candidate"})[0],"review_mixed")
    def test_direct(self):
        self.assertEqual(scope({"title":"롱리드 시퀀싱 데이터 생산","analysis_state":"candidate"})[0],"production_evidence")
    def test_secondary(self):
        self.assertEqual(scope({"title":"유전체 재분석","analysis_state":"candidate"})[0],"review_analysis_only")
    def test_lifecycle(self):
        self.assertEqual(scope({"title":"시퀀싱 생산","analysis_state":"cancelled"})[0],"cancelled")
    def test_exact_join(self):
        n={"bid_no":"a","bid_order":"001","title":"RNA 시퀀싱","analysis_state":"candidate","budget_krw":"100"}
        a={"bid_no":"a","bid_order":"1","company":"Vendor","award_krw":"90"}
        self.assertEqual(audit([n],[a])[2]["screened_award_krw"],90)
        self.assertEqual(audit([n],[a,a])[2]["screened_award_krw"],0)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--notices",type=Path);p.add_argument("--awards",type=Path);p.add_argument("--out",type=Path)
    p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not all((a.notices,a.awards,a.out)):p.error("require notices, awards and out")
    n,r,s=audit(read(a.notices),read(a.awards));a.out.mkdir(parents=True,exist_ok=True)
    write(a.out/"scope_notice_review.csv",n);write(a.out/"scope_award_review.csv",r)
    (a.out/"scope_summary.json").write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({**s,"vendors":s["vendors"][:10]},ensure_ascii=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
