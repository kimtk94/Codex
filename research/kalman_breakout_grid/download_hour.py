"""Download one bounded UTC hour of public Dukascopy quotes; no credentials."""
import argparse
import csv
import hashlib
import json
import lzma
import struct
import urllib.request
import urllib.error
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Provider integer quote precision; restricted to this pilot universe.
SCALE={"XAUUSD":1000,"EURUSD":100000,"USDJPY":1000,"BTCUSD":10,"ETHUSD":10}

def decode(raw, hour, symbol):
    payload=lzma.decompress(raw)
    record=struct.Struct(">IIIff")
    if not payload or len(payload)%record.size:
        raise ValueError("empty or malformed tick archive")
    last=-1
    for offset,ask,bid,av,bv in record.iter_unpack(payload):
        if not last <= offset < 3600000 or not 0 < bid <= ask:
            raise ValueError("invalid quote ordering or prices")
        last=offset
        yield ((hour+timedelta(milliseconds=offset)).isoformat(),
               bid/SCALE[symbol],ask/SCALE[symbol])

def fetch_raw(url, attempts=4, opener=None, sleep=None):
    """Retry transient provider failures only; never invent quotes."""
    opener = opener or urllib.request.urlopen
    sleep = sleep or time.sleep
    req = urllib.request.Request(url,headers={"User-Agent":"KalmanResearch/1.0"})
    for attempt in range(attempts):
        try:
            with opener(req,timeout=30) as response:
                raw = response.read(20_000_001)
            if len(raw)>20_000_000:
                raise ValueError("archive too large")
            return raw
        except urllib.error.HTTPError as exc:
            if exc.code not in (408,429,500,502,503,504) or attempt+1==attempts:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt+1==attempts:
                raise
        delay=5*2**attempt
        print(f"transient quote download failure; retry {attempt+2}/{attempts} after {delay}s",flush=True)
        sleep(delay)
    raise RuntimeError("unreachable retry state")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("symbol",choices=SCALE)
    p.add_argument("hour",help="UTC YYYY-MM-DDTHH")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    hour=datetime.strptime(a.hour,"%Y-%m-%dT%H").replace(tzinfo=timezone.utc)
    if hour+timedelta(hours=1)>datetime.now(timezone.utc):
        raise ValueError("hour not complete")
    url=(f"https://datafeed.dukascopy.com/datafeed/{a.symbol}/"
         f"{hour.year:04d}/{hour.month-1:02d}/{hour.day:02d}/"
         f"{hour.hour:02d}h_ticks.bi5")
    raw=fetch_raw(url)
    rows=list(decode(raw,hour,a.symbol))
    # Broad 2024 pilot sanity bounds, not independent quote certification.
    bounds={"BTCUSD":(20000,120000),"ETHUSD":(1000,6000)}
    if hour.year==2024 and a.symbol in bounds:
        lo,hi=bounds[a.symbol]
        if any(not lo<=bid<=ask<=hi for _,bid,ask in rows):
            raise ValueError("crypto price scale plausibility HOLD")
    a.out.parent.mkdir(parents=True,exist_ok=True)
    with a.out.open("x",newline="",encoding="utf-8") as f:
        writer=csv.writer(f)
        writer.writerow(["timestamp","bid","ask"])
        writer.writerows(rows)
    a.out.with_suffix(".manifest.json").write_text(json.dumps({
        "symbol":a.symbol,"hour":hour.isoformat(),"source":url,
        "raw_sha256":hashlib.sha256(raw).hexdigest(),
        "csv_sha256":hashlib.sha256(a.out.read_bytes()).hexdigest(),
        "scale":SCALE[a.symbol],"rows":len(rows),
        "instrument_class":"crypto_cfd_quote" if a.symbol in ("BTCUSD","ETHUSD") else "broker_quote",
        "first":rows[0],"last":rows[-1],
        "status":"PILOT_UNCERTIFIED"
    },indent=2)+"\n",encoding="utf-8")

if __name__=="__main__":
    main()
