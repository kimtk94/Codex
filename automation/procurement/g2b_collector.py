"""G2B public bid discovery: bounded, resumable, auditable collector (stdlib only)."""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import os
import re
import sqlite3
import sys
import time
import unicodedata
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, unquote
from urllib.request import urlopen

BASE = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02"
LEGACY_BASE = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService"
KINDS = {"service": "Servc", "goods": "Thng", "foreign": "Frgcpt", "other": "Etc"}
GROUPS = {
    "genome": ("유전체", "전장유전체", "genome", "genomic", "WGS", "WES", "엑솜"),
    "transcriptome": ("전사체", "RNA-seq", "RNAseq", "transcriptome", "mRNA", "RNA sequencing"),
    "single_cell": ("단일세포", "싱글셀", "single cell", "scRNA"),
    "spatial": ("공간전사체", "공간오믹스", "spatial transcript", "spatial omics", "Visium"),
    "long_read": ("롱리드", "장독해", "long read", "PacBio", "Nanopore", "ONT sequencing"),
    "proteome": ("단백체", "단백질체", "proteom", "Olink", "LC-MS", "mass spectrometry"),
    "metabolome": ("대사체", "metabolom"),
    "microbiome": ("마이크로바이옴", "메타게놈", "metagenom", "microbiom", "16S rRNA"),
    "epigenome": ("후성유전체", "메틸화", "epigenom", "methylation", "ATAC-seq"),
    "multiomics": ("멀티오믹스", "다중오믹스", "multi-omics", "multiomics", "바이오빅데이터", "오믹스"),
    "sequencing": ("시퀀싱", "염기서열", "sequencing", "NGS"),
}
TERMS = tuple(dict.fromkeys(t for values in GROUPS.values() for t in values)) + ("데이터 생산", "정보 생산", "유전자발현", "유전자 발현", "유전자 분석")
# Keep procurement lifecycle revisions; a repeated exact payload is deduplicated only.
def norm(s):
    return re.sub(r"[^\w가-힣]", "", unicodedata.normalize("NFKC", str(s)).casefold())

def classify(title):
    compact = norm(title)
    return [group for group, aliases in GROUPS.items()
            if any(norm(alias) in compact for alias in aliases)]

def windows(start, end, days=7):
    if end < start or not 1 <= days <= 7:
        raise ValueError("invalid date range or window")
    while start <= end:
        stop = min(end, start + dt.timedelta(days=days - 1))
        yield start, stop
        start = stop + dt.timedelta(days=1)

def api_call(kind, term, start, stop, page, size, legacy=False):
    suffix = "" if legacy else "02"
    operation = "getBidPblancListInfo" + KINDS[kind] + ("PPSSrch" if term else "") + suffix
    params = {"type": "json", "inqryDiv": "1", "inqryBgnDt": start.strftime("%Y%m%d")+"0000",
              "inqryEndDt": stop.strftime("%Y%m%d")+"2359", "pageNo": page, "numOfRows": size}
    if term:
        params["bidNtceNm"] = term
    return (LEGACY_BASE if legacy else BASE) + "/" + operation, params

class ApiError(Exception):
    pass

class BudgetExhausted(ApiError):
    pass

class Client:
    def __init__(self, key, max_calls=500, delay=0.35):
        self.key = unquote(key)
        self.max_calls = max_calls
        self.delay = delay
        self.calls = 0

    def __call__(self, url, params):
        for attempt in range(4):
            if self.calls >= self.max_calls:
                raise BudgetExhausted("request budget reached")
            self.calls += 1
            if self.delay:
                time.sleep(self.delay)
            try:
                with urlopen(url + "?" + urlencode({**params, "serviceKey": self.key}), timeout=35) as response:
                    raw = response.read()
            except HTTPError as exc:
                if exc.code not in (429, 500, 502, 503, 504):
                    raise ApiError("HTTP status " + str(exc.code)) from None
            except (URLError, TimeoutError, OSError):
                pass
            else:
                try:
                    return parse_response(json.loads(raw))
                except (UnicodeError, ValueError, TypeError, KeyError) as exc:
                    raise ApiError("invalid JSON/API response; inspect portal configuration") from None
            if attempt < 3:
                time.sleep(2 ** attempt)
        raise ApiError("transport retries exhausted")

def parse_response(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        raise ApiError("unexpected response envelope (possibly authentication or XML error)")
    response = payload["response"]
    code = str(response.get("header", {}).get("resultCode", ""))
    if code not in ("00", "0"):
        raise ApiError("API result code " + (code if code.isdigit() else "unknown"))
    body = response["body"]
    total = int(body["totalCount"])
    if total < 0:
        raise ApiError("negative totalCount")
    items = body.get("items")
    if isinstance(items, dict):
        items = items.get("item", items)
    if items in (None, ""):
        items = []
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
        raise ApiError("invalid items shape")
    return total, items

SCHEMA = """
CREATE TABLE IF NOT EXISTS records(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, bid_no TEXT, bid_order TEXT,
  title TEXT, groups TEXT NOT NULL, payload TEXT NOT NULL,
  fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, kind TEXT, term TEXT, begin_date TEXT, end_date TEXT,
  status TEXT NOT NULL, row_count INTEGER, error TEXT, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS observations(
  job_id TEXT NOT NULL, record_id TEXT NOT NULL,
  PRIMARY KEY(job_id, record_id)
);
CREATE INDEX IF NOT EXISTS bid_idx ON records(bid_no,bid_order);
"""

def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def connect(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db

def job_id(kind, term, start, stop, legacy):
    return json.dumps([kind, term, str(start), str(stop), legacy], ensure_ascii=False)

def store(db, kind, job, row):
    raw = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    identity = hashlib.sha256((kind + "\x00" + raw).encode()).hexdigest()
    title = str(row.get("bidNtceNm") or "")
    db.execute("INSERT OR IGNORE INTO records VALUES(?,?,?,?,?,?,?,?)",
               (identity, kind, str(row.get("bidNtceNo") or ""), str(row.get("bidNtceOrd") or ""),
                title, json.dumps(classify(title)), raw, timestamp()))
    db.execute("INSERT OR IGNORE INTO observations VALUES(?,?)", (job, identity))

def run_job(db, client, kind, term, start, stop, size=100, legacy=False, refresh=False):
    job = job_id(kind, term, start, stop, legacy)
    prior = db.execute("SELECT status,row_count FROM jobs WHERE id=?", (job,)).fetchone()
    if prior and prior[0] == "complete" and not refresh:
        return False, prior[1]
    def state(status, count, error=None):
        db.execute("INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                   (job, kind, term, str(start), str(stop), status, count, error, timestamp()))
        db.commit()
    state("running", 0)
    received, expected, page, hashes = 0, None, 1, set()
    try:
        while True:
            url, params = api_call(kind, term, start, stop, page, size, legacy)
            total, rows = client(url, params)
            if expected is None:
                expected = total
            elif expected != total:
                raise ApiError("totalCount changed during pagination; retry window")
            if not rows and received < expected:
                raise ApiError("empty page before expected total")
            fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            if rows and fingerprint in hashes:
                raise ApiError("repeated page")
            hashes.add(fingerprint)
            if received + len(rows) > expected:
                raise ApiError("received more rows than totalCount")
            for row in rows:
                store(db, kind, job, row)
            db.commit()
            received += len(rows)
            if received == expected:
                break
            page += 1
        state("complete", received)
        return True, received
    except (ApiError, BudgetExhausted) as exc:
        db.rollback()
        state("failed", received, str(exc))
        raise

def export_candidates(db, path):
    fields = ["kind","bid_no","bid_order","title","groups","agency","demand_agency",
              "published","deadline","estimated_price_krw","allocated_budget_krw",
              "notice_status","source_url","record_hash","fetched_at"]
    count = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=fields)
        writer.writeheader()
        for rid,kind,no,order,title,groups,raw,fetched in db.execute(
            "SELECT id,kind,bid_no,bid_order,title,groups,payload,fetched_at FROM records ORDER BY bid_no,bid_order,id"):
            row = json.loads(raw)
            # Keep every keyword-search hit, even if title classification misses it.
            term_hit = db.execute("SELECT 1 FROM observations o JOIN jobs j ON o.job_id=j.id WHERE o.record_id=? AND j.term<>'' LIMIT 1",(rid,)).fetchone()
            if groups == "[]" and not term_hit:
                continue
            vals = [kind,no,order,title,";".join(json.loads(groups)),row.get("ntceInsttNm",""),
                    row.get("dminsttNm",""),row.get("bidNtceDt",""),row.get("bidClseDt",""),
                    row.get("presmptPrce",""),row.get("asignBdgtAmt",""),row.get("ntceKindNm",""),
                    row.get("bidNtceDtlUrl") or row.get("bidNtceUrl",""),rid,fetched]
            # Spreadsheet formula injection protection for untrusted text fields.
            vals = ["'" + v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@","\t","\r")) else v for v in vals]
            writer.writerow(dict(zip(fields,vals)))
            count += 1
    return count

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=dt.date.fromisoformat)
    parser.add_argument("--end", type=dt.date.fromisoformat)
    parser.add_argument("--kind", choices=KINDS, action="append")
    parser.add_argument("--term", action="append")
    parser.add_argument("--broad", action="store_true", help="Scan all titles, not just keyword search.")
    parser.add_argument("--legacy", action="store_true", help="Explicit pre-02 endpoint; never silently fall back.")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--max-calls", type=int, default=500)
    parser.add_argument("--window-days", type=int, default=7)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(Tests)
        return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1
    if not args.start or not args.end or args.max_calls < 1 or not 1 <= args.page_size <= 100 or (args.broad and args.term):
        parser.error("require start/end, positive budget, page size 1..100, and either broad or term")
    kinds = args.kind or ["service"]
    terms = [""] if args.broad else (args.term or TERMS)
    periods = list(windows(args.start, args.end, args.window_days))
    count = len(periods) * len(kinds) * len(terms)
    print(json.dumps({"windows":len(periods),"kinds":kinds,"terms":len(terms),"jobs":count,
                      "minimum_requests_before_paging":count,"max_calls_this_run":args.max_calls}))
    if args.plan:
        return 0
    key = os.getenv("G2B_API_KEY") or os.getenv("DATA_GO_KR_SERVICE_KEY")
    if not key:
        parser.error("set G2B_API_KEY or DATA_GO_KR_SERVICE_KEY outside source control")
    if not args.db:
        parser.error("--db required for collection")
    client = Client(key, args.max_calls)
    completed = skipped = failed = 0
    with connect(args.db) as db:
        for start, stop in periods:
            for kind in kinds:
                for term in terms:
                    if client.calls >= args.max_calls:
                        break
                    try:
                        fresh,_ = run_job(db,client,kind,term,start,stop,args.page_size,args.legacy,args.refresh)
                        completed += int(fresh)
                        skipped += int(not fresh)
                    except ApiError as exc:
                        failed += 1
                        print("Job stopped: " + str(exc),file=sys.stderr)
                        # Fail closed on unknown auth/schema/transport errors; retry on next invocation.
                        break
                if failed or client.calls >= args.max_calls:
                    break
            if failed or client.calls >= args.max_calls:
                break
        summary = {"planned_jobs":count,"completed_this_run":completed,"skipped_complete":skipped,
                   "failed":failed,"requests":client.calls,
                   "remaining_this_plan":count-completed-skipped}
        if args.export:
            summary["exported_candidate_versions"] = export_candidates(db,args.export)
        print(json.dumps(summary))
    return 2 if failed or count-completed-skipped else 0

class Tests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.start = dt.date(2026,1,1)
        self.stop = dt.date(2026,1,7)
    def tearDown(self):
        self.db.close()
    def test_windows_leap_and_boundaries(self):
        result = list(windows(dt.date(2024,2,26),dt.date(2024,3,5)))
        self.assertEqual(result,[(dt.date(2024,2,26),dt.date(2024,3,3)),(dt.date(2024,3,4),dt.date(2024,3,5))])
    def test_endpoint_and_dates(self):
        url,p = api_call("service","유전체",self.start,self.stop,1,100)
        self.assertTrue(url.endswith("getBidPblancListInfoServcPPSSrch02"))
        self.assertEqual(p["inqryEndDt"],"202601072359")
        self.assertNotIn("bidNtceNm",api_call("goods","",self.start,self.stop,1,100)[1])
    def test_classes(self):
        self.assertEqual(set(classify("단일세포 RNA-seq 전사체 생산")),{"single_cell","transcriptome"})
        self.assertEqual(classify("일반 제품 생산 시설"),[])
    def test_response_shapes(self):
        for items in ([{"a":1}],{"item":{"a":1}},{"a":1}):
            self.assertEqual(parse_response({"response":{"header":{"resultCode":"00"},"body":{"totalCount":1,"items":items}}}),(1,[{"a":1}]))
        with self.assertRaises(ApiError):
            parse_response({"response":{"header":{"resultCode":"30"}}})
    def test_pagination_resume_and_dedup(self):
        rows = [{"bidNtceNo":"A","bidNtceOrd":"000","bidNtceNm":"유전체 생산"},
                {"bidNtceNo":"A","bidNtceOrd":"001","bidNtceNm":"유전체 생산 정정"}]
        calls=[]
        def fake(url,p):
            calls.append(p["pageNo"])
            return 2,[rows[p["pageNo"]-1]]
        self.assertEqual(run_job(self.db,fake,"service","유전체",self.start,self.stop,size=1),(True,2))
        self.assertEqual(run_job(self.db,fake,"service","유전체",self.start,self.stop,size=1),(False,2))
        self.assertEqual(calls,[1,2])
        run_job(self.db,fake,"service","생산",self.start,self.stop,size=1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM records").fetchone()[0],2)
    def test_failed_page_not_checkpointed(self):
        def repeat(url,p):
            return 2,[{"bidNtceNo":"A"}]
        with self.assertRaises(ApiError):
            run_job(self.db,repeat,"service","x",self.start,self.stop,size=1)
        self.assertEqual(self.db.execute("SELECT status FROM jobs").fetchone()[0],"failed")
    def test_empty_window(self):
        self.assertEqual(run_job(self.db,lambda u,p:(0,[]),"service","x",self.start,self.stop),(True,0))
    def test_changed_count(self):
        with self.assertRaises(ApiError):
            run_job(self.db,lambda u,p:(p["pageNo"]+1,[{"bidNtceNo":str(p["pageNo"])}]),"service","x",self.start,self.stop,size=1)

if __name__ == "__main__":
    sys.exit(main())
