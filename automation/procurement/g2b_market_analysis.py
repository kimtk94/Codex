"""Read-only analysis of G2B notices; never treat announced budget as awarded revenue."""
import argparse
import csv
import json
import re
import sqlite3
import unittest
import unicodedata
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

def norm(x):
    return re.sub(r"[^\w가-힣]", "", unicodedata.normalize("NFKC", str(x or "")).casefold())

def tags(title, original):
    t=norm(title)
    out=set(original)
    if "단백유전체" in t or "proteogenom" in t:
        out.add("proteome")
        # Do not remove genome when the title explicitly specifies separate genomic work.
        if not any(x in t.replace("단백유전체","").replace("proteogenom","") for x in ("유전체","genome","wgs","wes")):
            out.discard("genome")
    if any(x in t for x in ("공간전사","공간오믹스","spatial","visium","xenium","cosmx","geomx")):
        out.add("spatial")
    return sorted(out)

def status(r):
    value=str(r.get("ntceKindNm") or "")
    return "cancelled" if "취소" in value else "reissued" if "재공고" in value else "notice"

def rank(x):
    order=x["bid_order"]
    return (int(order) if str(order).isdigit() else -1,
            str(x["raw"].get("chgDt") or x["raw"].get("rgstDt") or x["raw"].get("bidNtceDt") or ""),
            x["fetched_at"], x["id"])

def extract(db):
    rows=[]
    for rid,kind,no,order,title,groups,payload,fetched in db.execute("SELECT id,kind,bid_no,bid_order,title,groups,payload,fetched_at FROM records"):
        if not no:
            continue
        rows.append(dict(id=rid,kind=kind,bid_no=no,bid_order=order,title=title,
                         tags=tags(title,json.loads(groups)),raw=json.loads(payload),fetched_at=fetched))
    return rows

def relevance(x):
    t=norm(x["title"])
    if any(w in t for w in ("absl3시설","시설신규허가","시설허가","시설검증","시설검사")):
        return "excluded_facility"
    if not x["tags"]:
        return "review_unclassified"
    if x["kind"]!="service":
        return "review_nonservice"
    if any(w in t for w in ("분석","생산","시퀀싱","염기서열","sequencing","profiling","profil","analysis")):
        return "production_candidate"
    return "review_scope"

def int_value(x):
    try:
        v=int(str(x).replace(",","").strip())
        return v if v>=0 else None
    except (TypeError,ValueError):
        return None

def analyze(rows):
    latest={}
    for row in rows:
        key=row["bid_no"]
        if key not in latest or rank(row)>rank(latest[key]):
            latest[key]=row
    # Explicit previous-notice links are stronger evidence than a shared project plan.
    # Never silently merge same-title projects without an explicit link.
    children=defaultdict(list)
    by_plan=defaultdict(list)
    for no,x in latest.items():
        prev=str(x["raw"].get("befBidBbancNo") or "").strip()
        if prev and prev!=no:
            children[prev].append(no)
        plan=str(x["raw"].get("orderPlanUntyNo") or "").strip()
        agency=str(x["raw"].get("dminsttCd") or x["raw"].get("dminsttNm") or "")
        if plan and agency:
            by_plan[(agency,plan)].append(no)
    output=[]
    for no,x in sorted(latest.items()):
        r=x["raw"]
        st=status(r)
        rel=relevance(x)
        prev=str(r.get("befBidBbancNo") or "").strip()
        plan=str(r.get("orderPlanUntyNo") or "").strip()
        agency=str(r.get("dminsttCd") or r.get("dminsttNm") or "")
        linked=[n for n in children.get(no,[]) if status(latest[n]["raw"])!="cancelled" and str(latest[n]["raw"].get("dminsttCd") or latest[n]["raw"].get("dminsttNm") or "")==agency]
        plan_peers=[n for n in by_plan.get((agency,plan),[]) if n!=no]
        state="cancelled" if st=="cancelled" else "superseded" if linked else "candidate" if rel=="production_candidate" else rel
        output.append({
            "bid_no":no,"bid_order":x["bid_order"],"notice_date":r.get("bidNtceDt",""),
            "deadline":r.get("bidClseDt",""),"title":x["title"],"kind":x["kind"],
            "agency":r.get("dminsttNm",""),"agency_code":r.get("dminsttCd",""),
            "tags":";".join(x["tags"]),"notice_status":r.get("ntceKindNm",""),
            "analysis_state":state,"previous_notice":prev,"previous_notice_missing":bool(prev and prev not in latest),
            "linked_successors":";".join(sorted(linked)),"plan_id":plan,
            "same_plan_peers":";".join(sorted(plan_peers)),
            "budget_krw":int_value(r.get("asignBdgtAmt")),"estimated_price_krw":int_value(r.get("presmptPrce")),
            "sales_exclusion":"excluded_customer" if "국립암센터" in norm(r.get("dminsttNm")) else "not_assessed",
            "source_url":r.get("bidNtceDtlUrl") or r.get("bidNtceUrl",""),"record_hash":x["id"],
        })
    return output

def attachment_inventory(rows):
    # Preserve files from earlier revisions even if a cancellation drops URLs.
    files={}
    for x in rows:
        r=x["raw"]
        fields=[(r.get("ntceSpecFileNm"+str(i)),r.get("ntceSpecDocUrl"+str(i)),"specification") for i in range(1,11)]
        fields.append(("standard_notice",r.get("stdNtceDocUrl"),"standard"))
        for name,url,typ in fields:
            if not url: continue
            try:
                parsed=urlsplit(url)
                permitted=parsed.scheme=="https" and parsed.hostname in ("www.g2b.go.kr","g2b.go.kr") and not parsed.username and not parsed.password and parsed.port in (None,443)
            except ValueError:
                permitted=False
            key=(x["bid_no"],x["bid_order"],str(url))
            files[key]={"bid_no":x["bid_no"],"bid_order":x["bid_order"],"file_name":name or "",
                        "type":typ,"url":url,"official_https":permitted}
    return sorted(files.values(),key=lambda x:(x["bid_no"],x["bid_order"],x["type"],x["file_name"]))

def summarize(rows, notices, files):
    candidates=[r for r in notices if r["analysis_state"]=="candidate"]
    agencies=defaultdict(lambda:{"notices":0,"budget_krw":0,"missing_budget":0})
    tech=Counter()
    for r in candidates:
        key=r["agency"] or "(unknown)"
        a=agencies[key]; a["notices"]+=1
        if r["budget_krw"] is None: a["missing_budget"]+=1
        else: a["budget_krw"]+=r["budget_krw"]
        tech.update(r["tags"].split(";"))
    return {"raw_versions":len(rows),"distinct_notices":len(notices),"states":dict(Counter(r["analysis_state"] for r in notices)),
            "candidate_budget_krw":sum(r["budget_krw"] or 0 for r in candidates),"candidate_missing_budget":sum(r["budget_krw"] is None for r in candidates),
            "candidate_with_missing_predecessor":sum(r["previous_notice_missing"] for r in candidates),
            "candidate_with_same_plan_peers":sum(bool(r["same_plan_peers"]) for r in candidates),
            "sales_excluded_candidates":sum(r["sales_exclusion"]=="excluded_customer" for r in candidates),
            "agency_summary":dict(sorted(agencies.items(),key=lambda kv:-kv[1]["budget_krw"])),
            "technology_counts_nonexclusive":dict(tech),"attachment_links":len(files),
            "official_attachment_links":sum(x["official_https"] for x in files),
            "attachment_notice_numbers":len({x["bid_no"] for x in files}),
            "limitations":"Title screening only. Candidate budget is a notice-based gross sum, not market size, contract value, unique project total, or proven eligibility. Explicit observed reissues excluded; unseen predecessors, same-plan lots and other duplication require review."}

def write_csv(path, rows):
    if not rows: return
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader()
        for row in rows:
            clean={k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")) else v) for k,v in row.items()}
            w.writerow(clean)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.db or not a.out: p.error("require --db and --out")
    with closing(sqlite3.connect(a.db.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        rows=extract(db)
    notices=analyze(rows); files=attachment_inventory(rows); report=summarize(rows,notices,files)
    a.out.mkdir(parents=True,exist_ok=True)
    write_csv(a.out/"notice_review.csv",notices)
    write_csv(a.out/"attachment_inventory.csv",files)
    (a.out/"market_snapshot.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=True))
    return 0

class Tests(unittest.TestCase):
    def row(self,no,order,raw,title="유전체 분석",kind="service"):
        return dict(id=no+order,kind=kind,bid_no=no,bid_order=order,title=title,tags=["genome"],raw={"dminsttCd":"A",**raw},fetched_at="")
    def test_cancelled_latest(self):
        r=analyze([self.row("a","000",{"asignBdgtAmt":"100"}),self.row("a","001",{"ntceKindNm":"취소공고","asignBdgtAmt":"100"})])
        self.assertEqual(r[0]["analysis_state"],"cancelled")
        self.assertEqual(summarize([],r,[])["candidate_budget_krw"],0)
    def test_explicit_reissue(self):
        r=analyze([self.row("a","000",{"asignBdgtAmt":"100"}),self.row("b","000",{"befBidBbancNo":"a","asignBdgtAmt":"150"})])
        self.assertEqual([x["analysis_state"] for x in r],["superseded","candidate"])
        self.assertEqual(summarize([],r,[])["candidate_budget_krw"],150)
    def test_shared_plan_not_merged(self):
        r=analyze([self.row("a","0",{"orderPlanUntyNo":"p"}),self.row("b","0",{"orderPlanUntyNo":"p"})])
        self.assertTrue(all(x["analysis_state"]=="candidate" and x["same_plan_peers"] for x in r))
    def test_tag_ambiguity(self):
        self.assertEqual(tags("단백유전체 당단백체 분석",["genome","proteome"]),["proteome"])
        self.assertIn("spatial",tags("Spatial 단일세포 RNA 분석",["single_cell"]))
    def test_facility(self):
        x=self.row("a","0",{},title="마이크로바이옴 ABSL-3시설 신규허가 검증 용역")
        self.assertEqual(relevance(x),"excluded_facility")
    def test_attachment_preserves_cancelled_revision(self):
        a=self.row("a","0",{"ntceSpecDocUrl1":"https://www.g2b.go.kr/a","ntceSpecFileNm1":"a.pdf"})
        b=self.row("a","1",{"ntceKindNm":"취소공고","ntceSpecDocUrl1":"https://evil.example/a"})
        files=attachment_inventory([a,b])
        self.assertEqual(len(files),2)
        self.assertEqual(sum(f["official_https"] for f in files),1)

if __name__=="__main__":
    raise SystemExit(main())
