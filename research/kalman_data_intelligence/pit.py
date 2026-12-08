"""SEC point-in-time candidate parser, explicit configuration and conservative availability."""
import argparse,datetime as dt,hashlib,json,os,pathlib,re,sys,time
import numpy as np
import pandas as pd
import requests
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import dump,POLICY
CUTOFF=pd.Timestamp("2026-12-04")
# Candidate CIKs only: current ticker/CIK mapping never certifies historical identity.
ISSUERS={"AAPL":320193,"MSFT":789019,"AMZN":1018724,"GOOGL":1652044,"META":1326801,"NVDA":1045810,"AMD":2488,"AVGO":1730168,"MU":723125,"TSLA":1318605,"PLTR":1321655,"COIN":1679788,"MSTR":1050446,"JPM":19617,"XOM":34088}
IDENTITY_FLOOR={"GOOGL":"2015-10-02","AVGO":"2018-04-04"}
TAGS={"assets":("Assets",),"equity":("StockholdersEquity",),"income":("NetIncomeLoss",),"revenue":("RevenueFromContractWithCustomerExcludingAssessedTax","Revenues","SalesRevenueNet")}
ANNUAL={"10-K","10-K/A"}
def submission_rows(data):
    if "filings" in data:data=data["filings"]["recent"]
    if not isinstance(data,dict) or "accessionNumber" not in data:raise ValueError("INVALID_SUBMISSIONS")
    n=len(data["accessionNumber"])
    fields=("accessionNumber","filingDate","acceptanceDateTime","form","reportDate")
    if any(len(data.get(k,[]))!=n for k in fields):raise ValueError("SUBMISSION_COLUMN_LENGTH")
    out={}
    for i in range(n):
        r={k:data[k][i] for k in fields}
        if r["form"] not in ANNUAL or not r["acceptanceDateTime"] or not r["reportDate"]:continue
        if r["accessionNumber"] in out and out[r["accessionNumber"]]!=r:raise ValueError("DUPLICATE_ACCESSION_CONFLICT")
        out[r["accessionNumber"]]=r
    return out

def accepted_day(s):
    t=pd.Timestamp(s)
    if t.tzinfo is None:raise ValueError("MISSING_ACCEPTANCE_TIMEZONE")
    return t.tz_convert("America/New_York").tz_localize(None).normalize()

def parse_facts(symbol,data,subs):
    if int(data["cik"])!=ISSUERS[symbol]:raise ValueError("CIK_MISMATCH")
    tax=data.get("facts",{}).get("us-gaap",{})
    by={}
    for metric,tags in TAGS.items():
        for priority,tag in enumerate(tags):
            for x in tax.get(tag,{}).get("units",{}).get("USD",[]):
                acc=x.get("accn");r=subs.get(acc)
                if r is None or x.get("form") not in ANNUAL or r["form"] not in ANNUAL:continue
                if x.get("filed")!=r["filingDate"] or x.get("end")!=r["reportDate"]:continue
                try:
                    filed=pd.Timestamp(x["filed"]).normalize();end=pd.Timestamp(x["end"]).normalize()
                    # Conservatively delay by two calendar days, then join on market signal date.
                    # This is an availability proxy, not certified actual dissemination.
                    known=max(filed,accepted_day(r["acceptanceDateTime"]))+pd.Timedelta(days=2)
                    if not (pd.Timestamp("2009-01-01")<=end<=filed<=known<=CUTOFF):continue
                    if symbol in IDENTITY_FLOOR and end<pd.Timestamp(IDENTITY_FLOOR[symbol]):continue
                    if metric in {"income","revenue"} and not (330<=(end-pd.Timestamp(x["start"])).days+1<=400):continue
                    if metric in {"assets","equity"} and "start" in x:continue
                    val=float(x["val"])
                    if not np.isfinite(val):continue
                except (ValueError,TypeError,KeyError):continue
                key=(acc,end,known,metric,priority)
                by.setdefault(key,set()).add(val)
    # Within one filing/metric, accept preferred tag only if there is no value conflict.
    metrics={}
    for (acc,end,known,metric,priority),vals in sorted(by.items()):
        key=(acc,end,known)
        z=metrics.setdefault(key,{})
        if metric in z:continue
        z[metric]=next(iter(vals)) if len(vals)==1 else None
    rows=[]
    for (acc,end,known),m in metrics.items():
        if any(m.get(k) is None for k in TAGS):continue
        if m["assets"]<=0 or m["revenue"]<=0:continue
        rows.append({"symbol":symbol,"accn":acc,"period_end":end,"available_date":known,"assets":m["assets"],"revenue":m["revenue"],"income":m["income"],"equity":m["equity"],"return_on_assets":m["income"]/m["assets"],"profit_margin":m["income"]/m["revenue"],"equity_assets":m["equity"]/m["assets"]})
    return pd.DataFrame(rows)

def asof_annual(ledger,signal_date):
    """Choose latest period known by signal; revisions are applied only when available."""
    if ledger.empty:return None
    t=pd.Timestamp(signal_date).normalize()
    z=ledger[ledger.available_date<=t]
    if z.empty:return None
    latest=z.period_end.max()
    a=z[z.period_end==latest].sort_values(["available_date","accn"])
    # Same-day conflicting accessions are unresolved, not silently selected.
    last=a[a.available_date==a.available_date.max()]
    if len(last)!=1:return None
    r=last.iloc[0].to_dict()
    prior=z[(latest-z.period_end).dt.days.between(330,400)]
    r["revenue_growth"]=None
    if not prior.empty:
        lastperiod=prior.period_end.max();prior=prior[prior.period_end==lastperiod]
        p=prior[prior.available_date==prior.available_date.max()]
        if len(p)==1 and p.iloc[0].revenue>0:r["revenue_growth"]=r["revenue"]/p.iloc[0].revenue-1
    return r

def vintage_asof(frame,signal_date):
    """Import contract for authorized ALFRED observations with actual vintage dates."""
    if frame.empty:return frame.copy()
    cols=["series","observation_date","vintage_date","value"]
    if not set(cols).issubset(frame.columns):raise ValueError("VINTAGE_SCHEMA")
    a=frame.copy()
    for c in ("observation_date","vintage_date"):a[c]=pd.to_datetime(a[c],errors="raise").dt.normalize()
    if (a.observation_date>a.vintage_date).any() or a.duplicated(["series","observation_date","vintage_date"]).any():raise ValueError("VINTAGE_CONFLICT")
    # Strictly earlier vintage day; no assumption of intraday release time.
    a=a[a.vintage_date<pd.Timestamp(signal_date).normalize()]
    return a.sort_values("vintage_date").drop_duplicates(["series","observation_date"],keep="last")

class Sec:
    def __init__(self,user_agent):
        if not re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+",user_agent or ""):raise ValueError("DECLARED_CONTACT_REQUIRED")
        self.headers={"User-Agent":user_agent,"Accept-Encoding":"gzip, deflate"}
        self.hashes={};self.blocked=False
    def get(self,path):
        if self.blocked:raise ValueError("SOURCE_ACCESS_HOLD")
        time.sleep(1.1)
        r=requests.get("https://data.sec.gov/"+path,headers=self.headers,timeout=35)
        if r.status_code in (403,429):self.blocked=True
        r.raise_for_status()
        self.hashes[path]=hashlib.sha256(r.content).hexdigest()
        return r.json()
    def issuer(self,symbol,cik):
        ident=f"CIK{cik:010d}"
        sub=self.get("submissions/"+ident+".json")
        if int(sub["cik"])!=cik or symbol not in sub.get("tickers",[]):raise ValueError("CURRENT_MAPPING_MISMATCH")
        rows=submission_rows(sub)
        for f in sub["filings"].get("files",[]):
            if f.get("filingTo","")<"2009-01-01" or f.get("filingFrom","")>"2026-12-04":continue
            name=f["name"]
            if not re.fullmatch(r"CIK\d{10}-submissions-\d+\.json",name):raise ValueError("UNEXPECTED_ARCHIVE_NAME")
            for k,v in submission_rows(self.get("submissions/"+name)).items():
                if k in rows and rows[k]!=v:raise ValueError("ARCHIVE_CONFLICT")
                rows[k]=v
        facts=self.get("api/xbrl/companyfacts/"+ident+".json")
        return parse_facts(symbol,facts,rows),len(rows)

def audit(out):
    out.mkdir(parents=True,exist_ok=True)
    ua=os.environ.get("KALMAN_SEC_USER_AGENT","")
    configured=bool(re.search(r"[^@\s]+@[^@\s]+\.[^@\s]+",ua))
    s=Sec(ua) if configured else None
    rows=[]
    for sym,cik in ISSUERS.items():
        r={"symbol":sym,"candidate_cik":cik,"identity_certified":False,"point_in_time_certified":False,"used_in_model":False}
        if not s:r.update(state="HOLD_DECLARED_CONTACT_NOT_CONFIGURED",annual_rows=0)
        else:
            try:
                a,n=s.issuer(sym,cik)
                r.update(state="PARSED_CANDIDATE_NOT_CERTIFIED" if len(a) else "HOLD_NO_COMPLETE_ANNUAL_RECORD",annual_rows=len(a),joined_submission_count=n)
                if len(a):
                    r.update(first_period=str(a.period_end.min().date()),last_period=str(a.period_end.max().date()),latest_available=str(a.available_date.max().date()),revised_periods=int((a.groupby("period_end").size()>1).sum()))
            except Exception as e:r.update(state="HOLD_SOURCE_OR_SCHEMA",annual_rows=0,reason=type(e).__name__) # avoid logging contact or URL
        rows.append(r);print("SEC",sym,r["state"],r["annual_rows"],flush=True)
    dump(out/"pit_receipt.json",{**POLICY,"state":"PIT_CANDIDATE_HOLD","candidate_issuers":len(rows),"rows":rows,"parsed_issuers":sum(r["annual_rows"]>0 for r in rows),"annual_records":sum(r["annual_rows"] for r in rows),"issuer_identity_certified":0,"point_in_time_certified":0,"sec_contact_configured":configured,"source_hashes":s.hashes if s else {},"alfred":{"state":"HOLD_AUTHORIZED_VINTAGE_ARCHIVE_NOT_SUPPLIED","import_contract":"vintage_asof","used_in_model":False},"notes":"actual published timestamp not verified; fixed two-day proxy; annual only; successor identity and historical delisted universe unresolved"})
    print("PIT_COMPLETE",len(rows),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args();audit(a.out)
