"""Official Treasury historical observation audit; no assertion of vintage fidelity."""
import argparse,concurrent.futures,hashlib,json,pathlib,xml.etree.ElementTree as ET,time,sys
import numpy as np
import pandas as pd
import requests
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import POLICY,dump,sha
URL="https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
YEARS=tuple(range(2010,2027))
FIELDS={"BC_3MONTH":"m3","BC_2YEAR":"y2","BC_5YEAR":"y5","BC_10YEAR":"y10","BC_30YEAR":"y30"}

def parse(blob,year):
    root=ET.fromstring(blob);rows=[]
    for p in root.iter():
        if p.tag.split("}")[-1]!="properties":continue
        d={c.tag.split("}")[-1]:c.text for c in p}
        dt=pd.Timestamp(d["NEW_DATE"]).normalize()
        if dt.year!=year:raise ValueError("YEAR_MISMATCH")
        if dt>pd.Timestamp("2026-12-04"):continue
        row={"date":dt}
        for k,v in FIELDS.items():
            val=d.get(k)
            row[v]=float(val) if val not in (None,"","N/A") else np.nan
        rows.append(row)
    a=pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    if len(a)<200 or a.date.duplicated().any():raise ValueError("INSUFFICIENT_OR_DUPLICATE_DATES")
    if not np.isfinite(a[list(FIELDS.values())].to_numpy()).all():raise ValueError("MISSING_RATE")
    if not a[list(FIELDS.values())].apply(lambda s:s.between(-5,30)).all().all():raise ValueError("RATE_RANGE")
    return a

def fetch(year):
    time.sleep(.4)
    try:
        r=requests.get(URL,params={"data":"daily_treasury_yield_curve","field_tdr_date_value":year},headers={"User-Agent":"KALMAN public research data validation"},timeout=30)
        r.raise_for_status()
        a=parse(r.content,year)
        return {"year":year,"state":"FORMAT_PASS","rows":len(a),"first":str(a.date.min().date()),"last":str(a.date.max().date()),"response_sha256":hashlib.sha256(r.content).hexdigest(),"source_url":r.url},a
    except Exception as e:return {"year":year,"state":"HOLD","reason":str(e)[:220]},None

def collect(out,years=YEARS):
    out.mkdir(parents=True,exist_ok=True)
    reports=[];parts=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
        for row,a in ex.map(fetch,years):
            reports.append(row)
            if a is not None:parts.append(a)
            print("TREASURY",row["year"],row["state"],row.get("rows",0),flush=True)
    result={**POLICY,"state":"OFFICIAL_HISTORICAL_OBSERVATIONS_ONLY","years_requested":list(years),"years_pass":len(parts),"rows":sum(r.get("rows",0) for r in reports),"year_reports":reports,"point_in_time_vintage_certified":False,"publication_timestamp_verified":False}
    if parts:
        a=pd.concat(parts,ignore_index=True).sort_values("date")
        assert not a.date.duplicated().any()
        a.to_csv(out/"rates.csv",index=False,date_format="%Y-%m-%d",float_format="%.8g")
        result["rates_sha256"]=sha(out/"rates.csv")
    dump(out/"treasury_receipt.json",result)
    print("TREASURY_COMPLETE",len(parts),len(years),result["rows"],flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--smoke",action="store_true");a=p.parse_args();collect(a.out,(2010,2025,2026) if a.smoke else YEARS)
