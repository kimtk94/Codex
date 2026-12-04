#!/usr/bin/env python3
"""Aggregate-only evidence for dynamic blank QQ issue-month cases; never promote."""
import collections
import datetime as dt
import json
import os
import re
from pathlib import Path
from urllib.parse import quote

from qq_mail_ingest import api, auth
from etax_original_tracking_proof import TRACKING_TOKEN, TRACKING_TAB, scalar
from etax_h_semantics_audit import signals

QQ_BOOK = "1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY"
QQ_TAB = "QQ 2026 Invoice Backfill"
EXTRACT_TAB = "CSS Tax Invoice Extract"
TRACKING_HEADER = ("CMS Invoice date","CMS Invoice Num","Customer Name","Amount",
                   "Sales","E tax number","remark","Cancel E tax number")
CAP = 100
MAX_ROWS = 20000
PAGE = 1000

def cell(row, i):
    return scalar(row[i]) if i < len(row) else ""

def amount(v):
    raw = scalar(v).replace(",", "")
    return int(raw.split(".")[0]) if re.fullmatch(r"[0-9]{1,15}(?:[.]0+)?", raw) else None

def date_hint(v):
    raw = scalar(v)
    try:
        if re.fullmatch(r"4[4-9][0-9]{3}(?:[.]0+)?",raw):
            d = dt.date(1899,12,30) + dt.timedelta(days=int(raw.split(".")[0]))
        elif re.fullmatch(r"2026[-./][0-9]{1,2}[-./][0-9]{1,2}",raw):
            d = dt.date(*map(int,re.split(r"[-./]",raw)))
        else:
            return None
        return d if d.year == 2026 else None
    except ValueError:
        return None

def target_set(qq, extracted):
    if (not qq or qq[0][:3] != ["invoice_number","issued_month","amount_krw"]
            or not extracted or extracted[0][:2] != ["invoice_number","amount_krw"]):
        raise ValueError("SOURCE_HEADER_HOLD")
    def index(rows):
        out = collections.defaultdict(list)
        for row in rows[1:]:
            if not isinstance(row,list):raise ValueError("SOURCE_ROW_HOLD")
            if cell(row,0):
                out[cell(row,0)].append(row)
        return out
    a,b = index(qq),index(extracted)
    out = {}
    for ident, records in a.items():
        if ident not in b or not any(not cell(row,1) for row in records):
            continue
        if len(records)!=1 or len(b[ident])!=1 or not re.fullmatch(r"[0-9]{10,15}",ident):
            raise ValueError("TARGET_ID_AMBIGUOUS")
        gross=amount(cell(records[0],2))
        if gross is None or gross<=0 or amount(cell(b[ident][0],1))!=gross:
            raise ValueError("TARGET_AMOUNT_CONFLICT")
        out[ident]=gross
    if not 1<=len(out)<=CAP:
        raise ValueError("TARGET_SCOPE_HOLD")
    return out

def audit(targets, rows):
    if not rows or tuple(cell(rows[0],i) for i in range(8))!=TRACKING_HEADER:
        raise ValueError("TRACKING_HEADER_HOLD")
    idx=collections.defaultdict(list)
    certs=collections.Counter()
    for row in rows[1:]:
        if not isinstance(row,list):raise ValueError("TRACKING_ROW_HOLD")
        if cell(row,1):idx[cell(row,1)].append(row)
        if cell(row,5):certs[cell(row,5)]+=1
    fields=("missing","duplicate_id","unique_id","gross_match","gross_conflict",
            "cms_date_hint_valid","cert_nonempty","cert_format_candidate",
            "cert_prefix_date_agrees","shared_cert_rows","cancel_link_present",
            "remark_positive_only","remark_negative_or_pending","combined_candidate_only")
    counts=dict.fromkeys(fields,0)
    for ident,gross in targets.items():
        matches=idx[ident]
        if not matches:
            counts["missing"]+=1;continue
        if len(matches)!=1:
            counts["duplicate_id"]+=1;continue
        counts["unique_id"]+=1
        row=matches[0]
        money_ok=amount(cell(row,3))==gross
        counts["gross_match" if money_ok else "gross_conflict"]+=1
        d=date_hint(cell(row,0))
        cert=cell(row,5)
        shape=bool(re.fullmatch(r"[0-9]{24}|[0-9]{8}-[0-9]{8}-[0-9]{8}",cert))
        prefix=bool(shape and d and cert.replace("-","").startswith(d.strftime("%Y%m%d")))
        shared=bool(cert and certs[cert]>1)
        cancel=bool(cell(row,7))
        marks=signals(cell(row,6))
        negative="NEGATIVE_OR_PENDING_WORD" in marks
        positive="ISSUANCE_WORD" in marks and not negative
        for k,v in (("cms_date_hint_valid",d is not None),("cert_nonempty",bool(cert)),
                    ("cert_format_candidate",shape),("cert_prefix_date_agrees",prefix),
                    ("shared_cert_rows",shared),("cancel_link_present",cancel),
                    ("remark_positive_only",positive),("remark_negative_or_pending",negative),
                    ("combined_candidate_only",money_ok and prefix and not shared and not cancel and positive)):
            counts[k]+=int(v)
    return dict(counts,target_count=len(targets),tracking_rows=len(rows)-1,
                status="HOLD_OFFICIAL_DATE_OWNER_AND_DEDUP",official_issue_date_proved=0,
                revenue_writes=0,source_writes=0,sheet_writes=0)

def google_read(session):
    root="https://sheets.googleapis.com/v4/spreadsheets/"+QQ_BOOK
    r=session.get(root,params={"fields":"sheets.properties(title,gridProperties)"},timeout=40)
    r.raise_for_status()
    sheets=r.json().get("sheets",[])
    def read(tab,cols,last):
        found=[s["properties"] for s in sheets if s.get("properties",{}).get("title")==tab]
        if len(found)!=1:raise ValueError("SOURCE_TAB_HOLD")
        grid=found[0]["gridProperties"]
        n=grid["rowCount"]
        if type(n) is not int or not 1<=n<=MAX_ROWS or grid["columnCount"]<cols:
            raise ValueError("SOURCE_GRID_HOLD")
        address=quote("'"+tab+"'!A1:"+last+str(n),safe="")
        resp=session.get(root+"/values/"+address,params={"valueRenderOption":"UNFORMATTED_VALUE"},timeout=45)
        resp.raise_for_status()
        rows=resp.json().get("values")
        if not isinstance(rows,list) or not rows or len(rows)>n:
            raise ValueError("SOURCE_RANGE_HOLD")
        return rows
    return target_set(read(QQ_TAB,3,"C"),read(EXTRACT_TAB,2,"B"))

def tracking_read(token):
    s=quote(TRACKING_TOKEN,safe="")
    catalog=api("GET",f"/open-apis/sheets/v3/spreadsheets/{s}/sheets/query",
                token,action="blank_month_tracking_catalog")
    found=[x for x in catalog.get("sheets",[]) if x.get("title")==TRACKING_TAB]
    if len(found)!=1 or not found[0].get("sheet_id"):
        raise ValueError("TRACKING_TAB_HOLD")
    sid=found[0]["sheet_id"]
    n=found[0].get("grid_properties",{}).get("row_count")
    if type(n) is not int or not 1<=n<=MAX_ROWS:
        raise ValueError("TRACKING_RANGE_HOLD")
    rows=[];revisions=[]
    for start in range(1,n+1,PAGE):
        end=min(n,start+PAGE-1)
        path=quote(f"{sid}!C{start}:J{end}",safe="")
        d=api("GET",f"/open-apis/sheets/v2/spreadsheets/{s}/values/{path}",token,
              action="blank_month_tracking_read")
        vr=d.get("valueRange")
        segment=vr.get("values") if isinstance(vr,dict) else None
        rev=d.get("revision")
        if not isinstance(segment,list) or len(segment)>end-start+1 or rev is None:
            raise ValueError("TRACKING_REVISION_OR_RANGE_HOLD")
        rows.extend(segment+[[]]*(end-start+1-len(segment)));revisions.append(rev)
    if len(rows)!=n or any(v!=revisions[0] for v in revisions):
        raise ValueError("TRACKING_REVISION_CHANGED")
    return rows

def main():
    result={"status":"SOURCE_UNAVAILABLE","official_issue_date_proved":0,
            "source_writes":0,"sheet_writes":0,"revenue_writes":0}
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
        credentials=service_account.Credentials.from_service_account_info(
            json.loads(os.environ["CKD_DRIVE_SA_JSON"]),
            scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
        session=AuthorizedSession(credentials)
        targets=google_read(session)
        token,_=auth()
        rows=tracking_read(token)
        if google_read(session)!=targets:
            raise ValueError("TARGET_SNAPSHOT_CHANGED")
        result=audit(targets,rows)
        result["target_set_reread_equal"]=True
        result["tracking_revision_checked"]=True
        result["atomic_cross_source_snapshot_proved"]=False
    except Exception as exc:
        result["error_type"]=type(exc).__name__
    result["verified_utc"]=dt.datetime.now(dt.timezone.utc).isoformat()
    Path("etax-blank-month-aggregate.json").write_text(json.dumps(result,sort_keys=True)+"\n",encoding="utf-8")
    print("ETAX_BLANK_MONTH_AGGREGATE "+json.dumps(result,sort_keys=True))
    return 0 if result["status"]=="HOLD_OFFICIAL_DATE_OWNER_AND_DEDUP" else 2

if __name__=="__main__":
    raise SystemExit(main())
