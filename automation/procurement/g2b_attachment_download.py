"""Bounded official G2B attachment downloader. No document execution or archive extraction."""
import argparse
import csv
import hashlib
import json
import os
import re
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

HOSTS={"www.g2b.go.kr","g2b.go.kr"}

def official(url):
    try:
        p=urlsplit(url)
        return p.scheme=="https" and p.hostname in HOSTS and not p.username and not p.password and p.port in (None,443)
    except ValueError:
        return False

class OfficialRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not official(newurl):
            raise ValueError("redirect outside official host")
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def signature(head,filename):
    suffix=Path(filename).suffix.lower()
    if head.startswith(b"%PDF-"):
        return ".pdf"
    if head.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        return ".hwp" if suffix==".hwp" else ".ole"
    if head.startswith((b"PK\x03\x04",b"PK\x05\x06",b"PK\x07\x08")):
        return suffix if suffix in (".zip",".hwpx",".docx",".xlsx") else ".zip"
    raise ValueError("unsupported file signature or non-document response")

def download(url,filename,out,max_bytes,opener):
    if not official(url):
        raise ValueError("non-official URL")
    token=hashlib.sha256(url.encode()).hexdigest()
    tmp=out/(token+".part")
    try:
        with opener.open(Request(url,headers={"User-Agent":"G2B procurement research/1.0","Accept":"application/octet-stream,application/pdf,*/*"}),timeout=12) as r:
            if not official(r.geturl()):
                raise ValueError("final URL outside official host")
            declared=r.headers.get("Content-Length")
            if declared and int(declared)>max_bytes:
                raise ValueError("declared size above limit")
            head=r.read(1024)
            ext=signature(head,filename)
            target=out/(token+ext)
            h=hashlib.sha256()
            n=0
            with tmp.open("wb") as f:
                chunk=head
                while chunk:
                    n+=len(chunk)
                    if n>max_bytes:
                        raise ValueError("download size above limit")
                    f.write(chunk);h.update(chunk)
                    chunk=r.read(65536)
            os.replace(tmp,target)
            return {"status":"downloaded","local_file":target.name,"bytes":n,"sha256":h.hexdigest()}
    finally:
        tmp.unlink(missing_ok=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--inventory",type=Path)
    p.add_argument("--out",type=Path)
    p.add_argument("--limit",type=int,default=5)
    p.add_argument("--max-mib",type=int,default=20)
    p.add_argument("--preserve-order",action="store_true",help="Retain a validated pre-ranked inventory order")
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.inventory or not a.out or not 1<=a.limit<=50 or not 1<=a.max_mib<=100: p.error("invalid arguments")
    a.out.mkdir(parents=True,exist_ok=True)
    ledger=a.out/"download_ledger.jsonl"
    completed={}
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            r=json.loads(line)
            if r.get("status")=="downloaded":
                file=a.out/r["local_file"]
                if file.parent==a.out and file.is_file() and hashlib.sha256(file.read_bytes()).hexdigest()==r["sha256"]:
                    completed[r["url_sha256"]]=r
    with a.inventory.open(encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    if not a.preserve_order:
        rows.sort(key=lambda r:(Path(r["file_name"]).suffix.lower()!=".pdf",r["bid_no"],r["bid_order"],r["file_name"]))
    result={"attempted":0,"downloaded":0,"failed":0,"already_downloaded":0}
    seen=set()
    opener=build_opener(OfficialRedirect())
    with ledger.open("a",encoding="utf-8") as log:
        for r in rows:
            url=r["url"]
            token=hashlib.sha256(url.encode()).hexdigest()
            if token in seen or not official(url): continue
            seen.add(token)
            if token in completed:
                result["already_downloaded"]+=1;continue
            if result["attempted"]>=a.limit: break
            result["attempted"]+=1
            meta={"bid_no":r["bid_no"],"bid_order":r["bid_order"],"file_name":r["file_name"],"url_sha256":token}
            try:
                meta.update(download(url,r["file_name"],a.out,a.max_mib*1024*1024,opener))
                result["downloaded"]+=1
            except (HTTPError,URLError,TimeoutError,OSError,ValueError) as e:
                meta.update(status="failed",reason=type(e).__name__,http_code=getattr(e,"code",None))
                result["failed"]+=1
            log.write(json.dumps(meta,ensure_ascii=False)+"\n");log.flush()
            time.sleep(0.5)
    print(json.dumps(result))
    return 0

class Tests(unittest.TestCase):
    def test_host(self):
        self.assertTrue(official("https://www.g2b.go.kr/a"))
        for x in ("http://www.g2b.go.kr/a","https://www.g2b.go.kr.evil.com/a","https://u@www.g2b.go.kr/a","https://www.g2b.go.kr:444/a"):
            self.assertFalse(official(x))
    def test_signature(self):
        self.assertEqual(signature(b"%PDF-1.7","notice.pdf"),".pdf")
        self.assertEqual(signature(b"PK\x03\x04","notice.hwpx"),".hwpx")
        with self.assertRaises(ValueError):
            signature(b"<html>login","notice.pdf")
    def test_redirect(self):
        r=Request("https://www.g2b.go.kr/a")
        with self.assertRaises(ValueError):
            OfficialRedirect().redirect_request(r,None,302,"",{},"https://example.com/")

if __name__=="__main__":
    raise SystemExit(main())
