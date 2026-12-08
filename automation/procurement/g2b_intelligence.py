"""Exact notice/award joins, mutually exclusive service buckets and evidence-linked profiles."""
import argparse
import csv
import hashlib
import json
import re
import unicodedata
import unittest
from collections import Counter, defaultdict
from pathlib import Path

ACTIVE={"production_evidence","analysis_candidate"}
def norm(x):
    return re.sub(r"[^\w가-힣]","",unicodedata.normalize("NFKC",str(x or "")).casefold())
def order(x):
    s=str(x or "").strip()
    return str(int(s)) if s.isdigit() else s
def key(row):
    return (row["bid_no"],order(row["bid_order"]))
def lot(row):
    return (*key(row),row.get("bid_class",""),row.get("rebid_no",""))
def amount(x):
    try:
        n=int(str(x).replace(",",""))
        return n if n>0 else None
    except (ValueError,TypeError):
        return None
def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def write(p,rows):
    if not rows:return
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
        for r in rows:
            w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in r.items()})
def category(n,evidence=None):
    if evidence:
        return evidence["primary_service"],"document_review"
    title=norm(n.get("title"))
    tags=set(str(n.get("tags") or "").split(";"))
    if any(x in title for x in ("sanger","올리고합성","일반염기서열분석")):
        return "sanger_oligo_review","title"
    if any(x in title for x in ("snpchip","snp칩","유전자칩","한국인칩","genotyping")):
        return "genotyping_array","title"
    if "spatial" in tags and "single_cell" in tags:
        return "spatial_single_cell_combined","title"
    if "proteome" in tags and "metabolome" in tags:
        return "proteome_metabolome_combined","title"
    if "long_read" in tags:
        return "long_read_multiomics" if "transcriptome" in tags and "genome" in tags else "long_read","title"
    if "microbiome" in tags:
        return "microbiome","title"
    if "spatial" in tags:return "spatial","title"
    if "single_cell" in tags or "단일핵" in title:return "single_cell_nucleus","title"
    if "proteome" in tags:return "proteomics","title"
    if "metabolome" in tags:return "metabolomics","title"
    if "epigenome" in tags:return "epigenomics","title"
    if "transcriptome" in tags and "genome" in tags:return "genome_transcriptome_combined","title"
    if "transcriptome" in tags:return "transcriptomics","title"
    if "genome" in tags:return "genomics_unresolved","title"
    if "sequencing" in tags:return "sequencing_unresolved","title"
    return "unresolved","title"

def evidence_map(path,attachments):
    if not path or not path.exists():return {}
    data=json.loads(path.read_text(encoding="utf-8"))
    ledger={x["local_file"]:x for x in (json.loads(l) for l in (attachments/"download_ledger.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()) if x.get("status")=="downloaded"}
    out={}
    for e in data:
        fname=e["local_file"]
        if Path(fname).name!=fname or fname not in ledger:raise ValueError("unverified evidence file")
        ref=ledger[fname]
        if key(ref)!=key(e) or hashlib.sha256((attachments/fname).read_bytes()).hexdigest()!=ref["sha256"]:raise ValueError("evidence lineage mismatch")
        if key(e) in out:raise ValueError("duplicate evidence key")
        if not e.get("pages") or not e.get("primary_service"):raise ValueError("missing evidence fields")
        out[key(e)]={**e,"source_sha256":ref["sha256"],"source_file_name":ref["file_name"]}
    return out

def recurring_title(t):
    s=unicodedata.normalize("NFKC",str(t or "")).casefold()
    s=re.sub(r"\b20\d{2}\s*년(?:도)?","",s)
    s=re.sub(r"[\[(]\s*(?:재공고|긴급|정정공고|\d+차|[ivx]+)\s*[\])]","",s)
    s=norm(s)
    return s if len(s)>=12 else ""

def analyze(notices,awards,evidence):
    nk={key(n):n for n in notices}
    if len(nk)!=len(notices):raise ValueError("duplicate notice key")
    counts=Counter(lot(a) for a in awards)
    matrix=defaultdict(lambda:{"lots":0,"award_krw":0})
    tech=defaultdict(lambda:{"lots":0,"award_krw":0})
    profiles=[]
    for a in awards:
        n=nk.get(key(a))
        val=amount(a.get("award_krw"))
        if not n or counts[lot(a)]!=1 or n["scope_state"] not in ACTIVE or val is None or not a.get("company"):continue
        e=evidence.get(key(n))
        primary,confidence=category(n,e)
        vendor=a.get("company_id") or a["company"]
        agency=n.get("agency_code") or n["agency"]
        v=matrix[(vendor,agency,primary)]
        v.update(company=a["company"],agency=n["agency"],service=primary)
        v["lots"]+=1;v["award_krw"]+=val
        tech[primary]["lots"]+=1;tech[primary]["award_krw"]+=val
        profiles.append({"bid_no":n["bid_no"],"bid_order":n["bid_order"],"bid_class":a.get("bid_class",""),"rebid_no":a.get("rebid_no",""),
            "company":a["company"],"agency":n["agency"],"title":n["title"],"award_krw":val,"award_date":a.get("award_date",""),
            "primary_service":primary,"classification_basis":confidence,"title_tags":n.get("tags",""),
            "budget_review":n.get("budget_review",""),"duplicate_review":a.get("duplicate_review",""),"sales_exclusion":n.get("sales_exclusion",""),
            "source_url":n.get("source_url",""),"spec_pages":e["pages"] if e else "","spec_method":e.get("method","") if e else "",
            "quantity":e.get("quantity","") if e else "","quantity_unit":e.get("quantity_unit","") if e else "",
            "source_sha256":e.get("source_sha256","") if e else ""})
    recurring=defaultdict(list)
    for n in notices:
        if n["scope_state"] not in ACTIVE:continue
        title=recurring_title(n["title"]);year=str(n.get("notice_date") or "")[:4]
        if title and re.fullmatch(r"20\d{2}",year):
            recurring[(n.get("agency_code") or n["agency"],title)].append(n)
    repeat=[]
    for rows in recurring.values():
        years=sorted({r["notice_date"][:4] for r in rows})
        if len(years)<2:continue
        last=max(rows,key=lambda r:r["notice_date"])
        repeat.append({"agency":last["agency"],"title":last["title"],"observed_years":";".join(years),
            "notice_ids":";".join(sorted({r["bid_no"] for r in rows})),"latest_notice":last["notice_date"],
            "status":"historical_title_match_only","source_url":last.get("source_url","")})
    totals=sum(p["award_krw"] for p in profiles)
    assert totals==sum(x["award_krw"] for x in matrix.values())==sum(x["award_krw"] for x in tech.values())
    assert len(profiles)==sum(x["lots"] for x in matrix.values())==sum(x["lots"] for x in tech.values())
    report={"profiles":len(profiles),"award_krw":totals,"vendor_agency_service_cells":len(matrix),"primary_services":len(tech),
            "document_evidence_notices":len(evidence),"document_evidence_awards":sum(p["classification_basis"]=="document_review" for p in profiles),
            "repeat_title_groups":len(repeat),"technology":dict(sorted(tech.items(),key=lambda x:-x[1]["award_krw"])),
            "limitations":"Award amounts are not contract amounts. Each lot assigned to exactly one service bucket; title-based classifications are provisional. Historical matches are not forecasts. Quantities from source documents are not automatically converted to sample unit prices."}
    return profiles,sorted(matrix.values(),key=lambda x:-x["award_krw"]),repeat,report
class Tests(unittest.TestCase):
    def test_primary(self):
        self.assertEqual(category({"title":"Proteome Metabolome","tags":"proteome;metabolome"})[0],"proteome_metabolome_combined")
        self.assertEqual(category({"title":"abc","tags":"genome;sequencing"},{"primary_service":"snp"})[0],"snp")
    def test_repeat(self):
        self.assertEqual(recurring_title("2025년 한국인 유전체 데이터 생산 (II)"),recurring_title("2026년 한국인 유전체 데이터 생산 (III)"))
    def test_conservation(self):
        n={"bid_no":"a","bid_order":"000","title":"유전체 생산","agency":"A","scope_state":"production_evidence","tags":"genome","notice_date":"2026-01-01"}
        a={"bid_no":"a","bid_order":"0","company":"V","award_krw":"100"}
        self.assertEqual(analyze([n],[a],{})[3]["award_krw"],100)
        self.assertEqual(analyze([n],[a,a],{})[3]["award_krw"],0)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--notices",type=Path);p.add_argument("--awards",type=Path);p.add_argument("--evidence",type=Path)
    p.add_argument("--attachments",type=Path);p.add_argument("--out",type=Path);p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not all((a.notices,a.awards,a.out,a.attachments)):p.error("missing paths")
    ev=evidence_map(a.evidence,a.attachments)
    profiles,matrix,repeat,report=analyze(read(a.notices),read(a.awards),ev)
    a.out.mkdir(parents=True,exist_ok=True)
    write(a.out/"award_profiles.csv",profiles);write(a.out/"vendor_agency_service.csv",matrix);write(a.out/"repeat_title_candidates.csv",repeat)
    write(a.out/"verified_spec_evidence.csv",list(ev.values()))
    (a.out/"intelligence_summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=True))
    return 0
if __name__=="__main__":raise SystemExit(main())
