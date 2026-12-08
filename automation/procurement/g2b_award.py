"""G2B award lookup by notice ID. No award row does not imply failed tender."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys
import unittest
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
from g2b_collector import Client,ApiError

BASE="https://apis.data.go.kr/1230000/as/ScsbidInfoService"
KINDS={"service":"Servc","goods":"Thng","foreign":"Frgcpt"}
ID=re.compile(r"^[A-Za-z0-9-]{5,40}$")
def collect_one(client,kind,no,endpoint=BASE):
    if not ID.fullmatch(no) or kind not in KINDS:
        raise ValueError("invalid notice identifier or kind")
    url=endpoint+"/getScsbidListSttus"+KINDS[kind]
    out=[];expected=None;page=1;seen=set()
    while True:
        total,rows=client(url,{"inqryDiv":"4","bidNtceNo":no,"type":"json","pageNo":page,"numOfRows":100})
        if expected is None: expected=total
        if expected!=total or (not rows and len(out)<total) or len(out)+len(rows)>total:
            raise ApiError("inconsistent pagination")
        for row in rows:
            if str(row.get("bidNtceNo") or "")!=no:
                raise ApiError("returned notice ID does not match request")
            encoded=json.dumps(row,sort_keys=True,ensure_ascii=False)
            if encoded in seen:
                raise ApiError("duplicate returned record")
            seen.add(encoded);out.append(row)
        if len(out)==total: return out
        page+=1

def collect(client,ids):
    jobs=[];rows=[]
    for kind,no in ids:
        try:
            items=collect_one(client,kind,no)
        except ApiError as e:
            jobs.append({"kind":kind,"bid_no":no,"status":"error","error":str(e)})
            break
        jobs.append({"kind":kind,"bid_no":no,"status":"complete","count":len(items)})
        rows.extend({"kind":kind,"data":r} for r in items)
    return {"schema":1,"collected_at":dt.datetime.now(dt.timezone.utc).isoformat(),"jobs":jobs,"rows":rows,
            "planned":len(ids),"calls":client.calls}

def amount(x):
    try:
        n=int(str(x).strip().replace(",",""))
        return n if n>0 else None
    except (ValueError,TypeError):return None

def normalized_order(x):
    s=str(x or "").strip()
    return str(int(s)) if s.isdigit() else s

def analysis(awards,notices):
    # Join exact bid number/order only; if an order is missing, keep unmatched.
    by_id={(r["bid_no"],normalized_order(r["bid_order"])):r for r in notices}
    rows=[];groups=defaultdict(list)
    for entry in awards:
        r=entry["data"]
        no=str(r.get("bidNtceNo") or "")
        order=str(r.get("bidNtceOrd") or "")
        corp=str(r.get("bidwinnrNm") or "").strip()
        won=amount(r.get("sucsfbidAmt"))
        note=by_id.get((no,normalized_order(order))) if order else None
        cls=str(r.get("bidClsfcNo") or "")
        rebid=str(r.get("rbidNo") or "")
        row={"bid_no":no,"bid_order":order,"bid_class":cls,"rebid_no":rebid,
             "company":corp,"company_id":str(r.get("bidwinnrBizno") or ""),"award_krw":won,
             "award_date":str(r.get("fnlSucsfDate") or ""),"award_rate":str(r.get("sucsfbidRate") or ""),
             "agency":str((note or {}).get("agency") or r.get("dminsttNm") or ""),
             "title":str((note or {}).get("title") or r.get("bidNtceNm") or ""),
             "notice_state":str((note or {}).get("analysis_state") or "unmatched"),
             "exact_notice_match":bool(note),"source_type":"award_not_contract"}
        # Multiple rows for a lot may be revisions or joint awards: never sum ambiguous results.
        key=(no,normalized_order(order),cls,rebid)
        groups[key].append(row)
        rows.append(row)
    totals=defaultdict(lambda:{"unique_award_lots":0,"award_krw":0})
    for group in groups.values():
        if len(group)!=1: continue
        r=group[0]
        if not(r["company"] and r["award_krw"] and r["exact_notice_match"] and r["notice_state"]=="candidate"):continue
        key=r["company_id"] or r["company"]
        v=totals[key];v["company"]=r["company"];v["unique_award_lots"]+=1;v["award_krw"]+=r["award_krw"]
    return rows,{"returned_award_rows":len(rows),"exact_notice_matches":sum(r["exact_notice_match"] for r in rows),
                 "ambiguous_lots":sum(len(g)>1 for g in groups.values()),
                 "company_summary":sorted(totals.values(),key=lambda v:-v["award_krw"]),
                 "limitations":"Award results only; not final contracts or total market. Blank/no results are not evidence of failure. Ambiguous award lots excluded from totals."}

def import_local(args):
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs7
    cert=x509.load_pem_x509_certificate((args.key_dir/"recipient.pem").read_bytes())
    key=serialization.load_pem_private_key((args.key_dir/"private.pem").read_bytes(),password=None)
    payload=pkcs7.pkcs7_decrypt_der(args.bundle.read_bytes(),cert,key,[])
    if not re.fullmatch(r"[0-9a-f]{64}",args.sha256) or hashlib.sha256(payload).hexdigest()!=args.sha256:
        raise ValueError("plaintext hash mismatch")
    batch=json.loads(payload)
    if batch.get("schema")!=1:raise ValueError("unexpected batch schema")
    complete={(j["kind"],j["bid_no"]):j["count"] for j in batch["jobs"] if j["status"]=="complete"}
    counts=Counter((r["kind"],r["data"].get("bidNtceNo")) for r in batch["rows"])
    if any(counts[k]!=n for k,n in complete.items()) or any(k not in complete for k in counts):
        raise ValueError("incomplete or inconsistent award batch")
    args.out.mkdir(parents=True,exist_ok=True)
    dbpath=args.out/"awards.sqlite"
    with closing(sqlite3.connect(dbpath)) as db,db:
        db.execute("CREATE TABLE IF NOT EXISTS imports(digest TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO imports VALUES(?,?)",(args.sha256,payload.decode("utf-8")))
    return rebuild_review(args.notices,args.out)

def rebuild_review(notices_path,out):
    with closing(sqlite3.connect((out/"awards.sqlite").resolve().as_uri()+"?mode=ro",uri=True)) as db:
        entries={}
        jobs={}
        for (text,) in db.execute("SELECT payload FROM imports"):
            b=json.loads(text)
            for j in b["jobs"]:
                k=(j["kind"],j["bid_no"])
                old=jobs.get(k)
                if not old or b["collected_at"]>=old[0]:
                    jobs[k]=(b["collected_at"],j)
            for row in b["rows"]:
                h=hashlib.sha256(json.dumps(row,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                entries[h]=row
        result=list(entries.values())
        n_imports=db.execute("SELECT count(*) FROM imports").fetchone()[0]
    with notices_path.open(encoding="utf-8-sig",newline="") as f:
        notices=list(csv.DictReader(f))
    rows,summary=analysis(result,notices)
    summary.update(imports=n_imports,lookup_jobs=len(jobs),complete_jobs=sum(j["status"]=="complete" for _,j in jobs.values()),
                   complete_no_rows=sum(j["status"]=="complete" and j["count"]==0 for _,j in jobs.values()))
    if rows:
        with (out/"award_review.csv").open("w",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
            for r in rows:w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in r.items()})
    (out/"award_summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=True))
    return 0

class Tests(unittest.TestCase):
    def test_exact_id(self):
        with self.assertRaises(ApiError):
            collect_one(lambda u,p:(1,[{"bidNtceNo":"wrong"}]),"service","R25BK01200314")
    def test_empty(self):
        self.assertEqual(collect_one(lambda u,p:(0,[]),"service","R25BK01200314"),[])
    def test_join_and_ambiguous(self):
        r={"kind":"service","data":{"bidNtceNo":"a","bidNtceOrd":"000","bidClsfcNo":"1","bidwinnrNm":"Vendor","sucsfbidAmt":"100"}}
        n=[{"bid_no":"a","bid_order":"0","analysis_state":"candidate","title":"x","agency":"A"}]
        self.assertEqual(analysis([r],n)[1]["company_summary"][0]["award_krw"],100)
        self.assertEqual(analysis([r,r],n)[1]["company_summary"],[])
        self.assertEqual(analysis([r],[])[1]["company_summary"],[])
    def test_bad_amount(self):
        self.assertIsNone(amount(""));self.assertIsNone(amount("0"));self.assertEqual(amount("1,200"),1200)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--self-test",action="store_true")
    p.add_argument("--notice",action="append",default=[])
    p.add_argument("--max-calls",type=int,default=40)
    p.add_argument("--output",type=Path)
    p.add_argument("--bundle",type=Path)
    p.add_argument("--rebuild-review",action="store_true")
    p.add_argument("--key-dir",type=Path)
    p.add_argument("--sha256")
    p.add_argument("--notices",type=Path)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if a.rebuild_review:
        if not all((a.notices,a.out)):p.error("rebuild arguments required")
        return rebuild_review(a.notices,a.out)
    if a.bundle:
        if not all((a.key_dir,a.sha256,a.notices,a.out)):p.error("import arguments required")
        return import_local(a)
    if not a.output or not a.notice or not 1<=a.max_calls<=200:p.error("collection arguments required")
    ids=list(dict.fromkeys(tuple(x.split(":",1)) for x in a.notice))
    key=os.getenv("G2B_AWARD_API_KEY")
    if not key:p.error("award API secret missing")
    client=Client(key,a.max_calls)
    batch=collect(client,ids)
    a.output.write_text(json.dumps(batch,ensure_ascii=False),encoding="utf-8")
    print(json.dumps({"planned":batch["planned"],"complete_jobs":sum(j["status"]=="complete" for j in batch["jobs"]),
          "no_rows_jobs":sum(j["status"]=="complete" and j["count"]==0 for j in batch["jobs"]),
          "errors":[j["error"] for j in batch["jobs"] if j["status"]=="error"],"award_rows":len(batch["rows"]),"requests":client.calls}))
    return 0 if len(batch["jobs"])==len(ids) and all(j["status"]=="complete" for j in batch["jobs"]) else 2
if __name__=="__main__":raise SystemExit(main())
