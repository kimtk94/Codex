"""Bounded independent HistData EURUSD training-only source pilot."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import tempfile
import urllib.request
import urllib.parse
import http.cookiejar
import zipfile
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from baseline import Tick
from warmup_readiness import split_block, timestamp
from quote_quality import metrics

SYMBOL="EURUSD"
MONTH="202401"
TARGET="2024-01-10T01"
HOURS=("2024-01-09T23","2024-01-10T00",TARGET)
HOST="www.histdata.com"
PAGE="https://www.histdata.com/download-free-forex-historical-data/?/ascii/tick-data-quotes/eurusd/2024/1"
MAX_ZIP=128*1024*1024
MAX_CSV=1024*1024*1024
EST=timezone(timedelta(hours=-5))

class Token(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="input" and a.get("id")=="tk" and a.get("value"):
            self.values.append(a["value"])

def check_origin(url):
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.hostname!=HOST or u.username or u.password or u.port not in (None,443):
        raise ValueError("provider origin HOLD")

class RestrictedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        check_origin(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def download(path):
    opener=urllib.request.build_opener(RestrictedRedirect(),urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    with opener.open(urllib.request.Request(PAGE,headers={"User-Agent":"Kalman research bounded pilot"}),timeout=30) as response:
        check_origin(response.geturl())
        html=response.read(2*1024*1024+1)
    if len(html)>2*1024*1024:
        raise ValueError("page size HOLD")
    parser=Token()
    parser.feed(html.decode("utf-8",errors="replace"))
    if len(parser.values)!=1:
        raise ValueError("download form HOLD")
    form=dict(tk=parser.values[0],date="2024",datemonth=MONTH,platform="ASCII",timeframe="T",fxpair=SYMBOL)
    req=urllib.request.Request("https://"+HOST+"/get.php",data=urllib.parse.urlencode(form).encode(),
        headers={"Referer":PAGE,"Origin":"https://"+HOST,"User-Agent":"Kalman research bounded pilot"})
    count=0
    with opener.open(req,timeout=60) as response,path.open("xb") as f:
        check_origin(response.geturl())
        while chunk:=response.read(1024*1024):
            count+=len(chunk)
            if count>MAX_ZIP:
                raise ValueError("archive size HOLD")
            f.write(chunk)
    if not zipfile.is_zipfile(path):
        raise ValueError("non-ZIP response HOLD")

def parse_stamp(value):
    if not re.fullmatch(r"[0-9]{8} [0-9]{9}",value) or value[:6]!=MONTH:
        raise ValueError("local timestamp/month HOLD")
    dt=datetime(int(value[:4]),int(value[4:6]),int(value[6:8]),
                int(value[9:11]),int(value[11:13]),int(value[13:15]),
                int(value[15:18])*1000,tzinfo=EST)
    return dt.astimezone(timezone.utc)

def parse_archive(path):
    starts={h:timestamp(h) for h in HOURS}
    selected={h:[] for h in HOURS}
    previous=None
    n=0
    duplicates=0
    with zipfile.ZipFile(path) as z:
        entries=z.infolist()
        if len(entries)>20 or sum(e.file_size for e in entries)>MAX_CSV:
            raise ValueError("ZIP expansion HOLD")
        matches=[e for e in entries if e.filename=="DAT_ASCII_"+SYMBOL+"_T_"+MONTH+".csv"]
        if len(matches)!=1 or any(e.flag_bits&1 for e in entries):
            raise ValueError("CSV identity/encryption HOLD")
        with z.open(matches[0]) as f,io.TextIOWrapper(f,encoding="ascii",newline="") as stream:
            for row in csv.reader(stream):
                if len(row)!=4:
                    raise ValueError("tick schema HOLD")
                dt=parse_stamp(row[0])
                ts=dt.timestamp()
                bid,ask,volume=map(float,row[1:])
                if not all(math.isfinite(x) for x in (bid,ask,volume)) or not 0<bid<=ask or volume<0:
                    raise ValueError("quote validity HOLD")
                if previous is not None and ts<previous:
                    raise ValueError("timestamp order HOLD")
                duplicates+=int(ts==previous)
                previous=ts
                n+=1
                for h,lo in starts.items():
                    if lo<=ts<lo+3600:
                        selected[h].append((dt,row[1],row[2]))
        # Verify all members, including auxiliary files, without extracting paths.
        if z.testzip() is not None:
            raise ValueError("ZIP CRC HOLD")
    if not n:
        raise ValueError("empty source HOLD")
    return selected,n,duplicates

def run(out,source=None):
    out=Path(out)
    out.mkdir(parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory() as td:
        path=Path(source) if source else Path(td)/"source.zip"
        if source is None:
            download(path)
        if path.stat().st_size>MAX_ZIP:
            raise ValueError("archive size HOLD")
        with path.open("rb") as f:
            digest=hashlib.file_digest(f,"sha256").hexdigest()
        selected,n,duplicates=parse_archive(path)
        parts=[[Tick(dt.timestamp(),float(b),float(a)) for dt,b,a in selected[h]] for h in HOURS]
        history,target=split_block(parts,TARGET)
        records=[]
        for h,part in zip(HOURS,parts,strict=True):
            p=out/(h+".csv")
            with p.open("x",newline="") as f:
                writer=csv.writer(f)
                writer.writerow(["timestamp","bid","ask"])
                writer.writerows((dt.isoformat(timespec="milliseconds"),b,a) for dt,b,a in selected[h])
            records.append(dict(hour_utc=h,role="target" if h==TARGET else "warmup",
                csv_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),quality=metrics(part,timestamp(h))))
        report=dict(status="READY_UNCERTIFIED",provider="HistData",instrument_class="provider_fx_quote",
            symbol=SYMBOL,source_page=PAGE,source_month=MONTH,source_sha256=digest,
            source_bytes=path.stat().st_size,source_rows=n,same_timestamp_pairs=duplicates,
            source_timezone="fixed UTC-05:00",history_ticks=len(history),target_ticks=len(target),hours=records,
            note="Independent training-only quotes, no exchange or executable liquidity certification; volume not used. Original ZIP hash retained, raw month not persisted.")
        (out/"manifest.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
        print("HISTDATA_PILOT "+json.dumps(report,allow_nan=False))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    try:
        run(a.out)
    except Exception as exc:
        # Never emit request tokens or raw provider HTML.
        a.out.mkdir(parents=True,exist_ok=True)
        (a.out/"hold.json").write_text(json.dumps(dict(status="HOLD",error_type=type(exc).__name__,
             http_status=getattr(exc,"code",None)),indent=2)+"\n")
        raise SystemExit("HistData pilot HOLD: "+type(exc).__name__)
