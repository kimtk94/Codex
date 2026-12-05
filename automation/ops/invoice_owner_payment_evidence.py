#!/usr/bin/env python3
"""Exact-key sales-tag / bank-receipt candidate audit, NOT financial certification.

Source authority: QQ original invoice and exact matched Feishu snapshots.
A sales label is not a signed owner decision. A receipt row is not a verified
bank settlement. Never change customer mail, invoice Actual, or exclusion ledgers.
"""
import collections
import datetime as dt
import json
import os
import re
import sys
from urllib.parse import quote

QQ="1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY"
CSS="1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI"
TARGET="CSS Invoice Owner Payment Evidence"
HEAD=["Invoice No","QQ Month","Gross KRW (VAT incl)","AMEA Project","H Contract",
      "Feishu Exact CMS/Project","Feishu Sales Tag","Feishu Amount",
      "Receipt Exact Invoice/Amount","Receipt Candidate Count","Receipt Amount Match",
      "Source Outstanding Date","Source eTax Date","Source Receipt Date",
      "Owner Decision","Paid Decision","Revenue Treatment","Checked KST","GitHub Run"]
SELF="Kim Taehoon"
INVOICE=re.compile(r"\d{10,15}\Z")

def money(value):
    t=str(value or "").replace(",","").replace("₩","").strip()
    if t.upper().endswith(" KRW"):t=t[:-4].strip()
    if not re.fullmatch(r"\d+",t):raise ValueError("INVALID_GROSS_AMOUNT")
    return int(t)

def table(rows,fields):
    if not rows or any(k not in rows[0] for k in fields):
        raise ValueError("SOURCE_HEADER_UNEXPECTED")
    return [dict(zip(rows[0],r)) for r in rows[1:] if r]

def value(row,key):
    return str(row.get(key,"") or "").strip()

def classify(invoice, qq, out, etax, receipts, sources):
    no=value(invoice,"Invoice Number")
    if not INVOICE.fullmatch(no):raise ValueError("INVALID_REVIEW_INVOICE")
    original=qq.get(no)
    if not original:raise ValueError("QQ_INVOICE_NOT_FOUND")
    gross=money(value(original,"amount_krw"))
    if gross!=money(value(invoice,"Gross KRW (VAT incl)")):
        raise ValueError("GAP_SOURCE_AMOUNT_DRIFT")
    project=value(original,"amea_project_id")
    h=value(original,"h_project_id")
    if not re.fullmatch(r"AMEA\d{10}",project) or not re.fullmatch(r"H\d+SC\d+",h):
        raise ValueError("ORIGINAL_PROJECT_ID_INVALID")
    x="X"+h[1:]
    fs=[]
    for r in out:
        if value(r,"CMS Invoice Number")==no:
            fs.append(("out",r,value(r,"Project Number"),value(r,"Sales"),
                       value(r,"Invoice Amount")))
    for r in etax:
        if value(r,"CMS Invoice Num")==no:
            fs.append(("tax",r,value(r,"Project Number"),value(r,"Sales"),
                       value(r,"Amount")))
    source_matches=[]
    for scope,row,found_x,sales,amount in fs:
        if found_x!=x:
            raise ValueError("FEISHU_CONTRACT_CONFLICT")
        if scope=="tax" and value(row,"Quotation Number")!=project:
            raise ValueError("FEISHU_AMEA_CONFLICT")
        if money(amount)!=gross:
            raise ValueError("FEISHU_GROSS_CONFLICT")
        source_matches.append((scope,sales))
    tags={s.strip().casefold() for _,s in source_matches if s.strip()}
    if len(tags)>1:
        status="CONFLICTING_SALES_TAG_REVIEW"
    elif not tags:
        status="NO_FEISHU_SALES_TAG"
    elif tags=={SELF.casefold()}:
        status="SELF_TAGGED_UNCONFIRMED"
    else:
        status="OTHER_TAGGED_REVIEW"
    # Receipt mirror contains three independent horizontal panels. An exact
    # reference and amount only proves an entry exists, not a bank settlement.
    found=[]
    for r in receipts:
        for cms,amt,day in (("CMS No.","Amount (KRW)","Deposit Date"),
                            ("CMS No. [2]","Amount","Date"),
                            ("CMS No. [3]","Amount [2]","Date [2]")):
            if value(r,cms)==no:
                if not value(r,day):
                    raise ValueError("RECEIPT_DATE_MISSING")
                found.append(money(value(r,amt)))
    matched=sum(v==gross for v in found)
    if found and matched!=len(found):
        receipt="AMOUNT_CONFLICT_REVIEW"
    elif matched:
        receipt="EXACT_AMOUNT_CANDIDATE"
    else:
        receipt="NO_EXACT_RECEIPT_EVIDENCE"
    return [no,value(invoice,"Issue Month"),gross,project,h,
        "MATCH" if source_matches else "NOT_FOUND",
        status,"MATCH_GROSS" if source_matches else "NOT_CHECKED",
        receipt,len(found),"MATCH" if matched else ("CONFLICT" if found else "NOT_CHECKED"),
        sources["Payment Outstanding"],sources["eTax Invoice"],sources["Payment Receipt"],
        "NOT_VERIFIED","NOT_VERIFIED","DO_NOT_AUTO_ADD","",""]

def build(gaps,originals,out,etax,receipts,manifest,*,quarantine_invalid_project=False):
    reviews=table(gaps,["Invoice Number","Issue Month","Gross KRW (VAT incl)"])
    qq=table(originals,["invoice_number","issued_month","amount_krw",
                        "amea_project_id","h_project_id"])
    original_map={value(r,"invoice_number"):r for r in qq}
    if len(original_map)!=len(qq):raise ValueError("DUPLICATE_QQ_ID")
    om=table(out,["CMS Invoice Number","Project Number","Sales","Invoice Amount"])
    tm=table(etax,["CMS Invoice Num","Project Number","Sales","Amount","Quotation Number"])
    rm=table(receipts,["CMS No.","Amount (KRW)","CMS No. [2]","Amount",
                       "CMS No. [3]","Amount [2]"])
    mm=table(manifest,["Source","Source Date","Source ID","Schema"])
    m={value(x,"Source"):x for x in mm}
    required=["Payment Outstanding","eTax Invoice","Payment Receipt"]
    for name in required:
        if name not in m or value(m[name],"Schema")!="HEADER_MATCHED":
            raise ValueError("FEISHU_SNAPSHOT_NOT_VALIDATED")
        if not re.fullmatch(r"20\d\d-\d\d-\d\d",value(m[name],"Source Date")):
            raise ValueError("FEISHU_SOURCE_DATE_MISSING")
    dates={k:value(m[k],"Source Date") for k in required}
    seen=set();outrows=[]
    for item in reviews:
        no=value(item,"Invoice Number")
        if no in seen:raise ValueError("DUPLICATE_GAP_REVIEW")
        seen.add(no)
        try:
            outrows.append(classify(item,original_map,om,tm,rm,dates))
        except ValueError as exc:
            if not quarantine_invalid_project or safe_failure_code(exc)!="ORIGINAL_PROJECT_ID_INVALID":
                raise
            # Exact invoice key and gross already checked by classify. Preserve
            # the key and explicit HOLD; do not infer project/receipt/owner.
            outrows.append([no,value(item,"Issue Month"),money(value(item,"Gross KRW (VAT incl)")),
                "","","NOT_CHECKED","PROJECT_ID_INVALID_HOLD","NOT_CHECKED",
                "NOT_CHECKED",0,"NOT_CHECKED",dates["Payment Outstanding"],
                dates["eTax Invoice"],dates["Payment Receipt"],
                "NOT_VERIFIED","NOT_VERIFIED","DO_NOT_AUTO_ADD","",""])
    return outrows

def stats(rows):
    return {"review_count":len(rows),"sales_tags":dict(collections.Counter(r[6] for r in rows)),
       "receipt_evidence":dict(collections.Counter(r[8] for r in rows)),
       "gross_vat_inclusive":sum(r[2] for r in rows),
       "owner_certified":0,"paid_certified":0,"revenue_auto_booked":0}

def diagnostic_ranges(catalog, specs):
    """Bound diagnostic reads to actual grid rows, without changing writer scope."""
    grids = {}
    for sheet in catalog.get("sheets", []):
        prop = sheet.get("properties", {})
        title = prop.get("title")
        if not isinstance(title, str) or title in grids:
            raise RuntimeError("DIAGNOSTIC_GRID_UNVERIFIED")
        grids[title] = prop.get("gridProperties", {})
    ranges = []
    for title, end_column, width in specs:
        grid = grids.get(title, {})
        rows, cols = grid.get("rowCount"), grid.get("columnCount")
        if (type(rows) is not int or not 1 <= rows <= 10000
                or type(cols) is not int or cols < width):
            raise RuntimeError("DIAGNOSTIC_GRID_UNVERIFIED")
        ranges.append("'" + title + "'!A1:" + end_column + str(rows))
    return ranges


def extended_amea_hold_count(rows, originals):
    # This is a format diagnostic, not identity/owner/payment certification.
    original_map = {value(r, "invoice_number"): r for r in table(
        originals, ["invoice_number", "amea_project_id", "h_project_id"])}
    return sum(
        r[6] == "PROJECT_ID_INVALID_HOLD"
        and bool(re.fullmatch(r"AMEA\d{7,}(?:-\d{1,3})?",
                              value(original_map.get(r[0], {}), "amea_project_id")))
        and not bool(re.fullmatch(r"AMEA\d{10}",
                                  value(original_map.get(r[0], {}), "amea_project_id")))
        and bool(re.fullmatch(r"H\d+SC\d+",
                              value(original_map.get(r[0], {}), "h_project_id")))
        for r in rows
    )


def main(*,diagnose_only=False):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    raw=os.environ.get("CKD_DRIVE_SA_JSON","")
    if not raw:raise RuntimeError("NO_SHEETS_CREDENTIAL")
    session=AuthorizedSession(service_account.Credentials.from_service_account_info(
        json.loads(raw),scopes=["https://www.googleapis.com/auth/spreadsheets"+(".readonly" if diagnose_only else "")]))
    def api(method,url,**kwargs):
        if diagnose_only and method!="GET":raise RuntimeError("DIAGNOSTIC_WRITE_REFUSED")
        r=session.request(method,url,timeout=60,**kwargs)
        r.raise_for_status()
        return r.json() if r.content else {}
    def read(book,ranges):
        endpoint="https://sheets.googleapis.com/v4/spreadsheets/"+book+"/values:batchGet"
        out=api("GET",endpoint,params=[("ranges",x) for x in ranges])
        ret=out.get("valueRanges",[])
        if len(ret)!=len(ranges):raise RuntimeError("INCOMPLETE_SHEETS_READ")
        return [v.get("values",[]) for v in ret]
    if diagnose_only:
        def catalog(book):
            return api("GET","https://sheets.googleapis.com/v4/spreadsheets/"+book,
                       params={"fields":"sheets(properties(title,gridProperties(rowCount,columnCount))"})
        original=read(QQ,diagnostic_ranges(catalog(QQ),[
            ("QQ 2026 Invoice Backfill","K",11)]))[0]
        gaps,outstanding,etax,receipts,manifest=read(CSS,diagnostic_ranges(catalog(CSS),[
            ("CSS Invoice Gap Review","L",12),
            ("Feishu Latest Outstanding","Q",17),
            ("Feishu Latest eTax","AI",35),
            ("Feishu Latest Receipts","Q",17),
            ("Feishu Source Manifest","G",7)]))
    else:
        # Existing approved writer scope is intentionally unchanged.
        original=read(QQ,["'QQ 2026 Invoice Backfill'!A1:K1000"])[0]
        gaps,outstanding,etax,receipts,manifest=read(CSS,[
           "'CSS Invoice Gap Review'!A1:L100",
           "'Feishu Latest Outstanding'!A1:Q500",
           "'Feishu Latest eTax'!A1:AI200",
           "'Feishu Latest Receipts'!A1:Q700",
           "'Feishu Source Manifest'!A1:G15"])
    result=build(gaps,original,outstanding,etax,receipts,manifest,quarantine_invalid_project=diagnose_only)
    if not result:raise RuntimeError("NO_GAP_REVIEW_ROWS")
    if diagnose_only:
        held=sum(r[6]=="PROJECT_ID_INVALID_HOLD" for r in result)
        print("CSS_OWNER_PAYMENT_DIAGNOSTIC="+json.dumps({
            "review_count":len(result),"project_id_hold":held,
            "extended_amea_format_hold":extended_amea_hold_count(result,original),
            "other_candidate_rows":len(result)-held,"source_writes":0,
            "owner_certified":0,"paid_certified":0},sort_keys=True))
        return
    run=os.environ.get("GITHUB_RUN_ID","")
    if not run.isdigit() or os.environ.get("GITHUB_REPOSITORY")!="kimtk94/Codex":
        raise RuntimeError("INVALID_GITHUB_RUN")
    url="https://github.com/kimtk94/Codex/actions/runs/"+run
    now=dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S KST")
    rows=[HEAD]+[r[:-2]+[now,url] for r in result]
    base="https://sheets.googleapis.com/v4/spreadsheets/"+CSS
    meta=api("GET",base+"?fields=sheets.properties(title,sheetId)")
    found=[s for s in meta.get("sheets",[]) if s.get("properties",{}).get("title")==TARGET]
    if not found:
        api("POST",base+":batchUpdate",json={"requests":[{"addSheet":{"properties":{
            "title":TARGET,"gridProperties":{"rowCount":100,"columnCount":19,
            "frozenRowCount":1}}}}]})
    a1=lambda area:base+"/values/"+quote("'"+TARGET+"'!"+area,safe="")
    existing=api("GET",a1("A1:S100")).get("values",[])
    if existing and existing[0]!=HEAD:raise RuntimeError("REVIEW_SHEET_HEADER_CHANGED")
    end=max(len(rows),len(existing))
    if end>100:raise RuntimeError("REVIEW_TOO_LARGE")
    padded=rows+[[""]*len(HEAD) for _ in range(end-len(rows))]
    api("PUT",a1("A1:S"+str(end))+"?valueInputOption=RAW",json={"values":padded})
    readback=api("GET",a1("A1:S"+str(len(rows)))).get("values",[])
    if len(readback)!=len(rows) or readback[0]!=HEAD or any(
            [str(x) for x in got[:17]]!=[str(x) for x in expected[:17]]
            for got,expected in zip(readback[1:],rows[1:])):
        raise RuntimeError("OWNER_PAYMENT_REVIEW_READBACK_MISMATCH")
    print("CSS_OWNER_PAYMENT_REVIEW="+json.dumps(stats(result),sort_keys=True))
    print("READ_ONLY_SOURCE;GENERATED_SHEET_ONLY;OWNER_NOT_VERIFIED;PAID_NOT_VERIFIED")

# Only exact, locally defined diagnostic codes may enter logs.
SAFE_VALUE_FAILURES = frozenset({
    "DUPLICATE_GAP_REVIEW",
    "DUPLICATE_QQ_ID",
    "FEISHU_AMEA_CONFLICT",
    "FEISHU_CONTRACT_CONFLICT",
    "FEISHU_GROSS_CONFLICT",
    "FEISHU_SNAPSHOT_NOT_VALIDATED",
    "FEISHU_SOURCE_DATE_MISSING",
    "GAP_SOURCE_AMOUNT_DRIFT",
    "INVALID_GROSS_AMOUNT",
    "INVALID_REVIEW_INVOICE",
    "ORIGINAL_PROJECT_ID_INVALID",
    "QQ_INVOICE_NOT_FOUND",
    "RECEIPT_DATE_MISSING",
    "SOURCE_HEADER_UNEXPECTED",
})
SAFE_RUNTIME_FAILURES = frozenset({
    "DIAGNOSTIC_WRITE_REFUSED",
    "DIAGNOSTIC_GRID_UNVERIFIED",
    "INVALID_DIAGNOSTIC_ARGUMENTS",
    "INCOMPLETE_SHEETS_READ",
    "INVALID_GITHUB_RUN",
    "NO_GAP_REVIEW_ROWS",
    "NO_SHEETS_CREDENTIAL",
    "OWNER_PAYMENT_REVIEW_READBACK_MISMATCH",
    "REVIEW_SHEET_HEADER_CHANGED",
    "REVIEW_TOO_LARGE",
})

def safe_failure_code(exc):
    if len(exc.args) != 1 or type(exc.args[0]) is not str:
        return "UNCLASSIFIED_FAILURE"
    if type(exc) is ValueError and exc.args[0] in SAFE_VALUE_FAILURES:
        return exc.args[0]
    if type(exc) is RuntimeError and exc.args[0] in SAFE_RUNTIME_FAILURES:
        return exc.args[0]
    return "UNCLASSIFIED_FAILURE"


if __name__=="__main__":
    try:
        if sys.argv[1:] not in ([],["--diagnose-only"]):
            raise RuntimeError("INVALID_DIAGNOSTIC_ARGUMENTS")
        main(diagnose_only=sys.argv[1:]==["--diagnose-only"])
    except Exception as exc:
        print("CSS_OWNER_PAYMENT_REVIEW_FAILED="+type(exc).__name__,file=sys.stderr)
        print("CSS_OWNER_PAYMENT_REVIEW_REASON="+safe_failure_code(exc),file=sys.stderr)
        sys.exit(1)
