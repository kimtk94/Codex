"""Source and intraday access audits; no source certification or live data use."""
import argparse, hashlib, json, pathlib, sys
import numpy as np
import pandas as pd
import requests
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import load,dump,sha,POLICY,CORE,CONTEXT

PROBES={"1m":"5d","5m":"1mo","60m":"1y"}
TICKERS=("SPY","QQQ","NVDA")

def daily(data,out,prior):
    out.mkdir(parents=True,exist_ok=True)
    b,m=load(data)
    ref=json.loads(prior.read_text(encoding="utf-8-sig"))
    before={r["symbol"]:r.get("sha256") for r in ref["symbols"]}
    after={r["symbol"]:r.get("sha256") for r in m["symbols"]}
    rows=[]
    for s in CORE+CONTEXT:
        if s not in b:raise ValueError("MISSING_SYMBOL:"+s)
        x=b[s];f=x.adj_close/x.close
        changes=(f/f.shift(1)-1).abs().gt(.0001)&f.notna()&f.shift(1).notna()
        r=x.close.pct_change(fill_method=None);adj=x.adj_close.pct_change(fill_method=None)
        rows.append({"symbol":s,"factor_change_days_gt_1bp":int(changes.sum()),"raw_vs_adjusted_return_difference_gt_1bp":int((r-adj).abs().gt(.0001).sum()),"nonpositive_volume_observed_days":int(((x.volume<=0)&x.close.notna()).sum()),"same_file_hash_as_batch03":bool(after.get(s) and after[s]==before.get(s)),"issuer_factor_certified":False,"identity_verified":False if s=="IONQ" else None})
    vix={"state":"SOURCE_UNAVAILABLE_HOLD"}
    f=data/"cboe_vix.csv"
    if f.exists():
        c=pd.read_csv(f);c["date"]=pd.to_datetime(c.DATE,format="%m/%d/%Y");c=c.set_index("date").CLOSE
        y=b["^VIX"].close
        d=(y-c.reindex(y.index)).abs().dropna()
        vix={"state":"CLOSE_COMPARISON_NOT_STOCK_PRICE_CERTIFICATION","pairs":len(d),"gt_0_05":int((d>.05).sum()),"mean_abs_delta":float(d.mean()) if len(d) else None,"max_abs_delta":float(d.max()) if len(d) else None}
    result={**POLICY,"state":"AUDIT_ONLY_HOLD","symbols":rows,"audited":len(rows),"issuer_certified":0,"same_file_hash_count":sum(r["same_file_hash_as_batch03"] for r in rows),"batch03_reference_manifest_sha256":sha(prior),"input_manifest_sha256":sha(data/"data_manifest.json"),"vix_crosscheck":vix,"forward_validation":"NO_NEW_PROSPECTIVE_EVIDENCE","identity_hold":["IONQ"],"limits":"factor changes are flags, not issuer-confirmed corporate actions; byte hashes are not semantic price equality"}
    dump(out/"daily_source_receipt.json",result)
    print("DAILY_SOURCE",len(rows),result["same_file_hash_count"],flush=True)

def probe(symbol,interval,window):
    url="https://query1.finance.yahoo.com/v8/finance/chart/"+symbol
    params={"interval":interval,"range":window,"includePrePost":"false"}
    try:
        r=requests.get(url,params=params,timeout=20,headers={"User-Agent":"Mozilla/5.0 (public research data verification)"})
        r.raise_for_status()
        x=r.json()["chart"]["result"][0]
        if x["meta"]["symbol"]!=symbol:raise ValueError("SYMBOL_MISMATCH")
        if x["meta"].get("dataGranularity")!=interval:raise ValueError("INTERVAL_MISMATCH")
        d=pd.to_datetime(x["timestamp"],unit="s",utc=True)
        q=pd.DataFrame(x["indicators"]["quote"][0],index=d)
        good=q[["open","high","low","close"]].notna().all(axis=1)&q[["open","high","low","close"]].gt(0).all(axis=1)
        if not good.any():raise ValueError("NO_VALID_BARS")
        a=q.loc[good];t=a.index.tz_convert("America/New_York")
        return {"symbol":symbol,"interval":interval,"requested_range":window,"state":"RECENT_BAR_FORMAT_PASS","bars":len(a),"invalid_rows":int((~good).sum()),"duplicate_timestamps":int(a.index.duplicated().sum()),"start_utc":a.index.min().isoformat(),"end_utc":a.index.max().isoformat(),"local_dates":int(t.normalize().nunique()),"sha256":hashlib.sha256(r.content).hexdigest(),"ten_year_qualified":False,"quotes_verified":False,"complete_sessions_verified":False}
    except Exception as e:return {"symbol":symbol,"interval":interval,"requested_range":window,"state":"HOLD","reason":str(e)[:240],"ten_year_qualified":False,"quotes_verified":False}

def intraday(symbol,out):
    out.mkdir(parents=True,exist_ok=True)
    rows=[probe(symbol,i,w) for i,w in PROBES.items()]
    result={**POLICY,"state":"ACCESS_AUDIT_ONLY","symbol":symbol,"rows":rows,"format_pass":sum(r["state"]=="RECENT_BAR_FORMAT_PASS" for r in rows),"ten_year_qualified":0,"quotes_verified":0,"raw_bars_published":False,"limits":"recent public bars only; no independent NBBO, historical minute depth or fill certification; no provider-limit bypass"}
    dump(out/"intraday_receipt.json",result)
    print("INTRADAY",symbol,result["format_pass"],"/3",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=["daily","intraday"]);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--data",type=pathlib.Path);p.add_argument("--prior",type=pathlib.Path);p.add_argument("--symbol",choices=TICKERS);a=p.parse_args()
    if a.action=="daily":daily(a.data,a.out,a.prior)
    else:intraday(a.symbol,a.out)
