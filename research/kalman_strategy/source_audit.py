"""Public macro/factor availability checks. Never use latest vintages in OOS features."""
import argparse,hashlib,io,json,pathlib,zipfile,re
import pandas as pd
import requests
from strategy_batch import POLICY,dump

SERIES=("DFF","DGS2","DGS10","T10Y2Y","BAMLH0A0HYM2","UNRATE","CPIAUCSL","INDPRO","PAYEMS","GDP","DTWEXBGS","M2SL")
FACTORS={
"ff3_daily":"F-F_Research_Data_Factors_daily_CSV.zip",
"ff5_daily":"F-F_Research_Data_5_Factors_2x3_daily_CSV.zip",
"momentum_daily":"F-F_Momentum_Factor_daily_CSV.zip"}
def fetch(url,params=None):
    r=requests.get(url,params=params,timeout=35,headers={"User-Agent":"KALMAN public research data validation"})
    r.raise_for_status()
    return r

def date_summary(d,v):
    d=pd.to_datetime(d,errors="coerce")
    v=pd.to_numeric(v,errors="coerce")
    a=d[v.notna()&d.notna()]
    a=a[(a>=pd.Timestamp("2010-01-01"))&(a<=pd.Timestamp("2026-12-04"))]
    if not len(a):raise ValueError("NO_OBSERVATIONS_IN_SCOPE")
    return {"n":len(a),"first":str(a.min().date()),"last":str(a.max().date())}

def macro():
    rows=[]
    url="https://fred.stlouisfed.org/graph/fredgraph.csv"
    # Four small requests; no retry on provider restriction.
    for start in range(0,len(SERIES),3):
        group=SERIES[start:start+3]
        try:
            r=fetch(url,{"id":",".join(group),"cosd":"2010-01-01","coed":"2026-12-04"})
            d=pd.read_csv(io.BytesIO(r.content));date=d.columns[0]
            if date not in {"DATE","observation_date"}:raise ValueError("CSV_DATE_HEADER_MISMATCH")
            for s in group:
                try:
                    rows.append({"id":s,"state":"LATEST_VINTAGE_FORMAT_PASS",**date_summary(d[date],d[s]),"sha256":hashlib.sha256(r.content).hexdigest(),"point_in_time":False,"used_in_models":False})
                except Exception as e:rows.append({"id":s,"state":"HOLD","reason":str(e)[:180],"used_in_models":False})
        except Exception as e:
            rows.extend({"id":s,"state":"HOLD","reason":str(e)[:180],"used_in_models":False} for s in group)
    return rows

def factors():
    rows=[]
    for key,file in FACTORS.items():
        try:
            r=fetch("https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"+file)
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                name=next(n for n in z.namelist() if n.lower().endswith(".csv"))
                if z.getinfo(name).file_size>20_000_000:raise ValueError("LARGE_ZIP")
                text=z.read(name).decode("latin-1")
            lines=[x for x in text.splitlines() if re.match(r"^\s*\d{8}\s*,",x)]
            if not lines:raise ValueError("NO_DAILY_ROWS")
            d=pd.read_csv(io.StringIO("\n".join(lines)),header=None)
            dt=pd.to_datetime(d[0].astype(str),format="%Y%m%d",errors="coerce")
            vals=pd.to_numeric(d[1],errors="coerce").where(lambda x:x>-90)
            rows.append({"id":key,"state":"FACTOR_FORMAT_PASS",**date_summary(dt,vals),"factor_columns":len(d.columns)-1,"sha256":hashlib.sha256(r.content).hexdigest(),"point_in_time":False,"used_in_models":False})
        except Exception as e:rows.append({"id":key,"state":"HOLD","reason":str(e)[:180],"used_in_models":False})
    return rows

def run(out):
    out.mkdir(parents=True,exist_ok=True)
    m=macro();f=factors()
    rows=m+f
    report={**POLICY,"state":"AVAILABILITY_AUDIT_ONLY","rows":rows,"source_count":len(rows),"format_pass":sum(x["state"].endswith("PASS") for x in rows),"point_in_time_qualified":0,"alfred":{"state":"HOLD_NO_VINTAGE_LEDGER","official_docs":"https://fred.stlouisfed.org/docs/api/fred/realtime_period.html","required":["release timestamp","vintage date","revision id","availability timestamp"]},"sec_fundamental":{"state":"NOT_STARTED","required":["issuer identity","filing accession","accepted timestamp","fiscal end","restatement lineage"]}}
    dump(out/"source_receipt.json",report)
    print("SOURCES",report["format_pass"],"/",len(rows),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args();run(a.out)
