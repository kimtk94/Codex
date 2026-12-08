"""Build source-linked review packets; only verified human evidence can approve specifications."""
import argparse,csv,hashlib,json,re,unittest
from pathlib import Path
from collections import Counter,defaultdict
from g2b_intelligence import key,evidence_map

FIELDS=("quantity","sequencing_depth","read_length","platform","restriction")
def load(p):return json.loads(p.read_text(encoding="utf-8"))
def save(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
def rows(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def review(candidates,documents,notices,evidence):
    docs={x["local_file"]:x for x in documents}
    if len(docs)!=len(documents):raise ValueError("duplicate document inventory")
    by={key(x):x for x in notices};groups=defaultdict(list);seen=set()
    for c in candidates:
        d=docs.get(c["local_file"])
        if not d or d["sha256"]!=c["sha256"] or key(c)!=key(d):raise ValueError("candidate/document lineage mismatch")
        if c.get("status")!="unverified_candidate" or c.get("field") not in FIELDS:raise ValueError("unexpected candidate state")
        identity=(c["local_file"],c["field"],c["locator"],c["line"],c["matched_text"],c["snippet"])
        if identity in seen:continue
        seen.add(identity);groups[c["local_file"]].append(c)
    packets=[];items=[]
    for fname,d in docs.items():
        cs=groups.get(fname,[])
        n=by.get(key(d),{})
        ev=evidence.get(key(d))
        approved_doc=bool(ev and ev.get("source_sha256")==d["sha256"])
        q={(c["value"].replace(",",""),c["unit"].casefold()) for c in cs if c["field"]=="quantity"}
        fields=Counter(c["field"] for c in cs)
        scope=n.get("scope_state","unmatched")
        score=0
        if scope in ("production_evidence","analysis_candidate"):
            score=20+15*bool(fields["quantity"])+10*bool(fields["platform"])+10*bool(fields["restriction"])
            score+=5*bool(fields["sequencing_depth"] or fields["read_length"])
            if len(q)>1:score+=10
            if n.get("sales_exclusion")=="excluded_customer":score-=10
            if approved_doc:score-=20
        state="review_candidates" if cs else "review_text_or_format" if d["state"]!="candidate_review_required" else "no_matching_fields"
        packet={"bid_no":d["bid_no"],"bid_order":d["bid_order"],"agency":n.get("agency",""),"title":n.get("title",""),"local_file":fname,"sha256":d["sha256"],"parser_state":d["state"],"scope_state":scope,"previous_manual_evidence":approved_doc,"candidate_fields":dict(fields),"distinct_quantity_expressions":len(q),"quantity_ambiguity":len(q)>1,"review_state":state,"priority":score,"source_url":n.get("source_url","")}
        packets.append(packet)
        # Grouping by location preserves ambiguity; never silently choose a quantity.
        loc=defaultdict(list)
        for c in cs:loc[c["locator"]].append(c)
        for k,values in loc.items():
            items.append({"local_file":fname,"sha256":d["sha256"],"bid_no":d["bid_no"],"bid_order":d["bid_order"],"locator":k,"candidates":values,"review_status":"pending_visual_review"})
    packets.sort(key=lambda x:(-x["priority"],x["bid_no"],x["local_file"]))
    return packets,items,{"documents":len(packets),"unique_candidates":len(seen),"review_locations":len(items),"quantity_ambiguity_documents":sum(p["quantity_ambiguity"] for p in packets),"manual_evidence_documents":sum(p["previous_manual_evidence"] for p in packets),"states":dict(Counter(p["review_state"] for p in packets)),"auto_approved":0,"limitations":"Extraction candidates are not verified specimen counts or requirements. Inspect original page or section; do not approve via keyword alone."}
def main_work(work):
    src=work/"analysis/spec_candidates";out=work/"analysis/spec_review";out.mkdir(parents=True,exist_ok=True)
    docs=load(src/"document_status.json")
    ev=evidence_map(work/"analysis/verified_specs.json",work/"attachments")
    packets,items,summary=review(load(src/"candidates.json"),docs,rows(work/"analysis/scope/scope_notice_review.csv"),ev)
    save(out/"document_queue.json",packets);save(out/"page_review.json",items);save(out/"summary.json",summary)
    return summary
class Tests(unittest.TestCase):
    def fixture(self):
        d={"local_file":"a.pdf","sha256":"a"*64,"bid_no":"R1","bid_order":"000","state":"candidate_review_required"}
        c={**d,"status":"unverified_candidate","field":"quantity","locator":"page:2","line":3,"value":"45","unit":"명","matched_text":"45명","snippet":"대상자 45명"}
        n={"bid_no":"R1","bid_order":"0","scope_state":"production_evidence"}
        return d,c,n
    def test_conflicts_remain(self):
        d,c,n=self.fixture();b={**c,"value":"90","unit":"검체","matched_text":"90검체","snippet":"분석 검체 90검체"}
        p,i,s=review([c,b,c],[d],[n],{})
        self.assertEqual(s["unique_candidates"],2)
        self.assertTrue(p[0]["quantity_ambiguity"])
        self.assertEqual(s["auto_approved"],0)
    def test_lineage(self):
        d,c,n=self.fixture()
        with self.assertRaises(ValueError):review([{**c,"sha256":"b"*64}],[d],[n],{})
    def test_manual_evidence_not_approval(self):
        d,c,n=self.fixture()
        p,_,s=review([c],[d],[n],{key(d):{"source_sha256":d["sha256"]}})
        self.assertTrue(p[0]["previous_manual_evidence"])
        self.assertEqual(s["auto_approved"],0)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work:p.error("verified workspace required")
    print(json.dumps(main_work(a.work),ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
