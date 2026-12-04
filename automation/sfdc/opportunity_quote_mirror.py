#!/usr/bin/env python3
"""SFDC Opportunity and Quotation mirror via existing Google Sheets. No Salesforce API."""
import datetime as dt
import hashlib
import json
import os
import sys
import urllib.parse
from followup_stage1 import auth, call, SOURCE_ID, OUTPUT_ID

SFDC_AUTO_ID = os.getenv("SFDC_AUTO_SHEET_ID", "11Kb6V-y5BYqHdbxZ_X3ZmOxsIFEk683yqELVjafcCac")
KST = dt.timezone(dt.timedelta(hours=9))
JOBS = [
    ("SFDC Opportunity Raw", SFDC_AUTO_ID, "Oppo list", 2000),
    ("Quotation", SFDC_AUTO_ID, "Quotation", 2000),
    ("SFDC Contacts", SFDC_AUTO_ID, "Contact", 2000),
    ("SFDC Settlement Raw", SFDC_AUTO_ID, "Setteled_Rawdata", 2000),
    ("SFDC Invoice Index", SFDC_AUTO_ID, "Issued Invoice", 2000),
    ("Quotation Approvals", SOURCE_ID, "Quotation Approval List", 2000),
    ("Quotation Invoice Match", SOURCE_ID, "Quotation Invoice Match", 2000),
    ("CSS Action Center", SOURCE_ID, "CSS Action Center", 2000),
    ("CSS Customer 360", SOURCE_ID, "CSS Customer 360", 2000),
    ("CSS Project Timeline", SOURCE_ID, "CSS Project Timeline", 6000),
    ("CSS Contract-SIF", SOURCE_ID, "CSS Contract-SIF Tracker", 2000),
    ("CSS Review Queue", SOURCE_ID, "CSS Review Queue", 2000),
    ("CSS Manual Issues", SOURCE_ID, "CSS Manual Issues", 2000),
    ("CSS Tax Invoices", SOURCE_ID, "CSS Tax Invoice List", 2000),
    ("CSS System Health", SOURCE_ID, "CSS System Health", 2000),
]
AUDIT_TAB = "SFDC Source Audit"
READINESS_TAB = "SFDC Report Readiness"
REQUIRED_FIELDS = {"SFDC Opportunity Raw": ["Opportunity ID", "Last Modified Date", "Stage", "Close Date"], "Quotation": ["SFDC Quotation ID", "Quotation ID", "Opportunity Name", "Active", "Last Modified Date"], "SFDC Contacts": ["Contact ID", "Last Modified Date", "Account ID"]}
AUDIT_HEADER = ["source_tab","record_count","first_seen_this_snapshot","last_checked_kst","content_changed","fingerprint_sha256","source_kind","freshness_verified"]

def range_data(session, source_id, tab, maxrows):
    q=urllib.parse.quote("'%s'!A1:AZ%d" % (tab.replace("'","''"), maxrows), safe="")
    return call(session,"GET","https://sheets.googleapis.com/v4/spreadsheets/%s/values/%s" % (source_id,q),
                stage="mirror_read:"+tab).get("values",[])

def ensure_tabs(session):
    root="https://sheets.googleapis.com/v4/spreadsheets/"+OUTPUT_ID
    metadata=call(session,"GET",root+"?fields=sheets.properties",stage="mirror_metadata")
    existing={s["properties"]["title"] for s in metadata.get("sheets",[])}
    todo=[{"addSheet":{"properties":{"title":tab}}} for tab in [job[0] for job in JOBS] + [AUDIT_TAB, READINESS_TAB] if tab not in existing]
    if todo:
        call(session,"POST",root+":batchUpdate",json={"requests":todo},stage="mirror_create_tabs")

def replace_tab(session, tab, values):
    base="https://sheets.googleapis.com/v4/spreadsheets/"+OUTPUT_ID+"/values/"
    clear_range=urllib.parse.quote("'%s'!A:AZ" % tab,safe="")
    call(session,"POST",base+clear_range+":clear",json={},stage="mirror_clear:"+tab)
    if values:
        encoded=urllib.parse.quote("'%s'!A1" % tab,safe="")
        call(session,"PUT",base+encoded+"?valueInputOption=RAW",
             json={"majorDimension":"ROWS","values":values},stage="mirror_write:"+tab)

# Only these two finance-linked projections are in this reviewed scope.
# Other existing mirror tabs and their writer ownership remain unchanged.
GUARDED_TABS = frozenset({"Quotation Invoice Match", "CSS Tax Invoices"})


def _column_name(number):
    result = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _mirror_grid(session, book, tab, limit):
    root = "https://sheets.googleapis.com/v4/spreadsheets/" + book
    data = call(session, "GET", root + "?fields=spreadsheetId,sheets(properties(sheetId,title,gridProperties))",
                stage="guarded_mirror_metadata:" + tab)
    if data.get("spreadsheetId") != book:
        raise RuntimeError("GUARDED_MIRROR_BOOK_MISMATCH")
    matches = [s.get("properties", {}) for s in data.get("sheets", [])
               if s.get("properties", {}).get("title") == tab]
    if len(matches) != 1:
        raise RuntimeError("GUARDED_MIRROR_TAB_MISSING_OR_AMBIGUOUS")
    prop = matches[0]
    grid = prop.get("gridProperties", {})
    n, w, sid = grid.get("rowCount"), grid.get("columnCount"), prop.get("sheetId")
    if (type(n) is not int or type(w) is not int or type(sid) is not int
            or not 1 <= n <= limit or not 1 <= w <= 52):
        raise RuntimeError("GUARDED_MIRROR_GRID_OUT_OF_BOUNDS")
    return sid, n, w


def _mirror_matrix(session, book, tab, grid, mode):
    _, n, w = grid
    address = "'%s'!A1:%s%d" % (tab.replace("'", "''"), _column_name(w), n)
    url = ("https://sheets.googleapis.com/v4/spreadsheets/" + book + "/values/"
           + urllib.parse.quote(address, safe="") + "?valueRenderOption=" + mode)
    response = call(session, "GET", url, stage="guarded_mirror_read:" + tab)
    rows = response.get("values", [])
    if (not isinstance(rows, list) or len(rows) > n
            or any(not isinstance(r, list) or len(r) > w for r in rows)):
        raise RuntimeError("GUARDED_MIRROR_MATRIX_INVALID")
    if _mirror_grid(session, book, tab, n) != grid:
        raise RuntimeError("GUARDED_MIRROR_GRID_CHANGED")
    return rows


def _rect(rows, width):
    if any(len(row) > width for row in rows):
        raise RuntimeError("GUARDED_MIRROR_WIDTH_SHRINK")
    return [list(row) + [""] * (width - len(row)) for row in rows]


def _same_matrix(left, right):
    # JSON equality keeps booleans and numbers distinct.
    return json.dumps(left, ensure_ascii=False, separators=(",", ":")) == json.dumps(
        right, ensure_ascii=False, separators=(",", ":"))


def guarded_source_rows(session, book, tab, limit):
    grid = _mirror_grid(session, book, tab, limit)
    rows = _mirror_matrix(session, book, tab, grid, "FORMATTED_VALUE")
    if len(rows) < 2 or not rows[0] or not any(any(v != "" for v in r) for r in rows[1:]):
        raise RuntimeError("GUARDED_MIRROR_SOURCE_EMPTY")
    # No change to the legacy source rendering contract; use displayed values.
    if not all(isinstance(v, str) for row in rows for v in row):
        raise RuntimeError("GUARDED_MIRROR_SOURCE_NOT_TEXT")
    return grid, rows


def guarded_replace_tab(session, tab, source_book, source_tab, limit, source_grid, rows):
    if tab not in GUARDED_TABS:
        raise RuntimeError("GUARDED_MIRROR_SCOPE")
    target_grid = _mirror_grid(session, OUTPUT_ID, tab, limit)
    old = _mirror_matrix(session, OUTPUT_ID, tab, target_grid, "UNFORMATTED_VALUE")
    formulas = _mirror_matrix(session, OUTPUT_ID, tab, target_grid, "FORMULA")
    if any(isinstance(v, str) and v.startswith("=") for r in formulas for v in r):
        raise RuntimeError("GUARDED_MIRROR_FORMULA_REVIEW")
    width = max(map(len, rows))
    if old and (old[0] != rows[0] or len(old) > len(rows)):
        raise RuntimeError("GUARDED_MIRROR_HEADER_OR_ROW_SHRINK")
    desired = _rect(rows, width)
    previous = _rect(old, width)
    if len(rows) > target_grid[1] or width > target_grid[2]:
        raise RuntimeError("GUARDED_MIRROR_TARGET_CAPACITY")
    # Fresh pre-write observations; not a cross-sheet transaction or CAS.
    current_grid, current_rows = guarded_source_rows(session, source_book, source_tab, limit)
    if current_grid != source_grid or not _same_matrix(current_rows, rows):
        raise RuntimeError("GUARDED_MIRROR_SOURCE_CHANGED")
    before = _mirror_matrix(session, OUTPUT_ID, tab, target_grid, "UNFORMATTED_VALUE")
    before_formulas = _mirror_matrix(session, OUTPUT_ID, tab, target_grid, "FORMULA")
    if not _same_matrix(before, old) or not _same_matrix(before_formulas, formulas):
        raise RuntimeError("GUARDED_MIRROR_TARGET_CHANGED")
    if _same_matrix(previous, desired):
        return "UNCHANGED"
    address = "'%s'!A1:%s%d" % (tab.replace("'", "''"), _column_name(width), len(rows))
    url = ("https://sheets.googleapis.com/v4/spreadsheets/" + OUTPUT_ID + "/values/"
           + urllib.parse.quote(address, safe="") + "?valueInputOption=RAW")
    # One scoped PUT only. Shared call() does not replay non-GET operations.
    call(session, "PUT", url, json={"majorDimension": "ROWS", "values": desired},
         stage="guarded_mirror_put:" + tab)
    observed = _mirror_matrix(session, OUTPUT_ID, tab, target_grid, "UNFORMATTED_VALUE")
    if not _same_matrix(_rect(observed, width), desired):
        raise RuntimeError("GUARDED_MIRROR_READBACK_MISMATCH")
    return "READBACK_MATCH"


def main():
    session=auth()
    ensure_tabs(session)
    summary={}
    previous={}
    try:
        prior=range_data(session,OUTPUT_ID,AUDIT_TAB,100)
        previous={row[0]:row for row in prior[1:] if len(row)>=6}
    except RuntimeError:
        pass
    audit=[AUDIT_HEADER]
    readiness=[["object","records","stable_id","modified_timestamp","required_field_check","missing_fields","promotion_status","source"]]
    for tab,source_id,source_tab,maxrows in JOBS:
        try:
            if tab in GUARDED_TABS:
                source_grid,rows=guarded_source_rows(session,source_id,source_tab,maxrows)
            else:
                rows=range_data(session,source_id,source_tab,maxrows)
        except RuntimeError as exc:
            # A missing SFDC_Auto share must never erase the last successful snapshot.
            if tab in GUARDED_TABS:
                raise RuntimeError("GUARDED_MIRROR_SOURCE_HOLD") from None
            summary[tab]={"status":"blocked","error":str(exc)}
            continue
        # Empty reads do not destroy last good data.
        if not rows:
            summary[tab]={"status":"empty_source_preserved"}
            continue
        digest=hashlib.sha256(json.dumps(rows,ensure_ascii=False,separators=(",",":")).encode("utf-8")).hexdigest()
        prior=previous.get(tab,[])
        changed="UNKNOWN" if not prior else ("YES" if prior[5]!=digest else "NO")
        first_seen=dt.datetime.now(KST).isoformat() if changed!="NO" else prior[2]
        audit.append([tab,max(0,len(rows)-1),first_seen,dt.datetime.now(KST).isoformat(),changed,digest,
                      "SFDC_Auto snapshot" if source_id==SFDC_AUTO_ID else "CSS email-derived sheet","NO"])
        if tab in REQUIRED_FIELDS:
            headers={str(h).strip().lower() for h in rows[0]}
            missing=[field for field in REQUIRED_FIELDS[tab] if field.lower() not in headers]
            readiness.append([tab,max(0,len(rows)-1),
                              "NO" if any(" id" in x.lower() for x in missing) else "YES",
                              "NO" if "Last Modified Date" in missing else "YES",
                              "PASS" if not missing else "FAIL",", ".join(missing),
                              "HOLD - report export not verified","SFDC_Auto snapshot"])
        if tab in GUARDED_TABS:
            guarded_status=guarded_replace_tab(session,tab,source_id,source_tab,maxrows,source_grid,rows)
            print("GUARDED_MIRROR_"+guarded_status+" tab="+tab,flush=True)
        else:
            replace_tab(session,tab,rows)
        summary[tab]={"status":"ok","records":max(0,len(rows)-1),"snapshot_changed":changed}
    # Keep the raw opportunity mirror hidden; the enriched visible Opportunity is
    # published only by active_quote_links.py after reconciliation.
    root="https://sheets.googleapis.com/v4/spreadsheets/"+OUTPUT_ID
    m=call(session,"GET",root+"?fields=sheets.properties",stage="raw_opportunity_visibility")
    raw=next((v["properties"] for v in m["sheets"] if v["properties"]["title"]=="SFDC Opportunity Raw"),None)
    if raw and not raw.get("hidden"):
        call(session,"POST",root+":batchUpdate",
             json={"requests":[{"updateSheetProperties":{"properties":{"sheetId":raw["sheetId"],"hidden":True},"fields":"hidden"}}]},
             stage="hide_raw_opportunity")
    if len(audit)>1:
        replace_tab(session,AUDIT_TAB,audit)
    if len(readiness)>1:
        replace_tab(session,READINESS_TAB,readiness)
    print(json.dumps({"status":"complete","sheets":summary,"checked_at":dt.datetime.now(KST).isoformat()},ensure_ascii=False))
    if summary["SFDC Opportunity Raw"]["status"]!="ok" or summary["Quotation"]["status"]!="ok":
        print("NOTICE: SFDC_Auto needs Viewer sharing with the CKD service account.",file=sys.stderr)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("SFDC mirror failed: %s" % (str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__),file=sys.stderr)
        sys.exit(1)
