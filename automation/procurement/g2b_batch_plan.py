"""Prepare independent procurement batches from the verified Drive working snapshot."""
import argparse,csv,datetime as dt,hashlib,json,sqlite3,unittest
from collections import Counter,defaultdict
from pathlib import Path
from contextlib import closing
import g2b_coverage as cov
import g2b_attachment_download as dl
from g2b_intelligence import key

def read(p):
    with p.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def write(p,rows,fields):
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
def dump(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding="utf-8")
def chunks(xs,n):
    return [xs[i:i+n] for i in range(0,len(xs),n)]
def plans(db,start,end,terms,kind,per_batch):
    m=cov.manifest(start,end,[kind],terms,cov.completed_coverage(db,start,end),100000)
    jobs=m.pop("selected_jobs")
    batches=[{"id":f"{kind}-{i+1:04d}","minimum_requests":len(rows),"call_limit":len(rows)+max(5,len(rows)//4),"jobs":rows} for i,rows in enumerate(chunks(jobs,per_batch))]
    return {"coverage":m,"batch_count":len(batches),"batches":batches,"execution":"planning_only; reserve daily quota including pagination and retries before dispatch"}
def attachment_queue(notices,inventory,ledger,limit,awards=(),as_of=None):
    by={key(n):n for n in notices}
    as_of=as_of or dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    useful_awards={key(a) for a in awards if a.get('classification_basis')!='document_review' and a.get('duplicate_review','').lower()!='true' and a.get('budget_review')!='unit_or_placeholder'}
    existing=Counter(key(r) for r in ledger if r.get('status')=='downloaded')
    done={r["url_sha256"] for r in ledger if r.get("status")=="downloaded"}
    candidates={}
    for r in inventory:
        n=by.get(key(r))
        if not n or n["scope_state"] not in ("production_evidence","analysis_candidate"):continue
        if not dl.official(r["url"]):continue
        h=hashlib.sha256(r["url"].encode()).hexdigest()
        if h in done:continue
        name=r["file_name"].casefold().replace(" ","")
        if not any(x in name for x in ("과업","제안요청","규격","시방","사양","specification","statementofwork","rfp")):continue
        if any(x in name for x in ("일반조건","계약예규","등록방법","서식","청렴","안내문")):continue
        try: budget=int(n.get("budget_krw") or 0)
        except ValueError:budget=0
        suffix=Path(r["file_name"]).suffix.lower()
        try: active=dt.date.fromisoformat(n.get("deadline","")[:10])>=as_of
        except ValueError:active=False
        eligible=n.get("sales_exclusion")!="excluded_customer"
        source_format=suffix in (".pdf",".hwp",".hwpx")
        if not source_format:continue
        priority=(active and eligible,key(n) in useful_awards and eligible,eligible,existing[key(n)]==0,budget,suffix in (".pdf",".hwpx"))
        item=(priority,r)
        if h not in candidates or priority>candidates[h][0]:candidates[h]=item
    ranked=sorted(candidates.values(),key=lambda x:x[0],reverse=True)
    # Diversify first pass: a large tender cannot crowd out other notice families.
    chosen=[];deferred=[];seen=set()
    for _,r in ranked:
        k=key(r)
        if k in seen:deferred.append(r);continue
        seen.add(k);chosen.append(r)
    return (chosen+deferred)[:limit],len(ranked)
def audit_awards(rows):
    # Mutually exclusive flags for downstream review; not a claim of final eligibility.
    counts=Counter(); amounts=Counter()
    for r in rows:
        val=int(r["award_krw"])
        if r.get("budget_review")=="unit_or_placeholder":state="unit_or_placeholder"
        elif r.get("duplicate_review","").lower()=="true":state="possible_duplicate"
        elif r.get("primary_service") in ("sanger_oligo","sanger_oligo_review","genotyping_array"):state="noncore_service"
        elif r.get("sales_exclusion")=="excluded_customer":state="excluded_sales_customer"
        elif r.get("classification_basis")!="document_review":state="title_only"
        else:state="document_supported"
        counts[state]+=1;amounts[state]+=val
    assert sum(counts.values())==len(rows)
    assert sum(amounts.values())==sum(int(r["award_krw"]) for r in rows)
    return {"rows":len(rows),"counts":dict(counts),"amount_krw":dict(amounts),"note":"Review categories are exclusive by priority; neither title-only nor document-supported awards are confirmed contracts."}
class Tests(unittest.TestCase):
    def test_chunks(self):
        self.assertEqual(chunks(list(range(5)),2),[[0,1],[2,3],[4]])
    def test_attachments(self):
        n={"bid_no":"a","bid_order":"0","scope_state":"production_evidence","budget_krw":"100"}
        r={"bid_no":"a","bid_order":"0","file_name":"과업지시서.pdf","url":"https://www.g2b.go.kr/a"}
        bad={**r,"file_name":"입찰공고문.pdf","url":"https://www.g2b.go.kr/b"}
        q,total=attachment_queue([n],[r,bad,r],[],5)
        self.assertEqual((q,total),([r],1))
    def test_priority_and_diversity(self):
        a={"bid_no":"a","bid_order":"000","scope_state":"production_evidence","budget_krw":"500","deadline":"2026-12-31"}
        b={**a,"bid_no":"b","deadline":"2026-01-01","budget_krw":"900"}
        def item(n,s):return {"bid_no":n["bid_no"],"bid_order":"0","file_name":"과업지시서"+s+".hwpx","url":"https://www.g2b.go.kr/"+n["bid_no"]+s}
        q,total=attachment_queue([a,b],[item(a,"1"),item(a,"2"),item(b,"1")],[],2,as_of=dt.date(2026,12,9))
        self.assertEqual([x["bid_no"] for x in q],["a","b"])
        self.assertEqual(total,3)
    def test_audit(self):
        a={"award_krw":"100","budget_review":"unit_or_placeholder","duplicate_review":"true"}
        self.assertEqual(audit_awards([a])["amount_krw"],{"unit_or_placeholder":100})
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path);p.add_argument("--end",type=dt.date.fromisoformat,default=dt.date(2026,12,7))
    p.add_argument("--attachment-limit",type=int,default=10);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work or not 1<=a.attachment_limit<=30:p.error("verified temporary work path and bounded attachment limit required")
    w=a.work;out=w/"analysis"/"batch_plan";out.mkdir(parents=True,exist_ok=True);db=w/"data"/"procurement.sqlite"
    historical=plans(db,dt.date(2021,1,1),dt.date(2025,12,31),cov.BASELINE,"service",50)
    expansion=plans(db,dt.date(2026,1,1),a.end,cov.EXTENDED,"service",50)
    goods=plans(db,dt.date(2026,1,1),a.end,cov.BASELINE,"goods",50)
    for name,plan in (("historical",historical),("expanded_2026",expansion),("goods_2026",goods)):dump(out/(name+".json"),plan)
    n=read(w/"analysis"/"scope"/"scope_notice_review.csv")
    inv=read(w/"analysis"/"attachment_inventory.csv")
    ledger=[json.loads(l) for l in (w/"attachments"/"download_ledger.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    profiles=read(w/"analysis"/"intelligence"/"award_profiles.csv")
    q,total=attachment_queue(n,inv,ledger,a.attachment_limit,profiles)
    write(out/"priority_attachments.csv",q,list(inv[0]))
    award=audit_awards(profiles)
    dump(out/"award_quality.json",award)
    report={"historical":{"jobs":historical["coverage"]["missing_windows"],"batches":historical["batch_count"]},
            "expanded_2026":{"jobs":expansion["coverage"]["missing_windows"],"batches":expansion["batch_count"]},
            "goods_2026":{"jobs":goods["coverage"]["missing_windows"],"batches":goods["batch_count"]},
            "priority_spec_files":total,"selected_spec_files":len(q),"award_quality":award}
    dump(out/"batch_summary.json",report);print(json.dumps(report,ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
