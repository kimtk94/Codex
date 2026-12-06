#!/usr/bin/env python3
"""Refresh NBA Action Pool from existing Google Sheets sources, preserving decisions.

No changes to NBA Decision Checkboxes. Does not send mail or modify SFDC.
Stops safely before writing if candidate count exceeds pool grid capacity.
"""
import os
import sys
import re
import json
import time
from googleapiclient.errors import HttpError
from datetime import datetime, timedelta, timezone
from googleapiclient.discovery import build
from nba_google_auth import auth
from today_action_v2 import mail_rows
from today_action_top10 import css_rows
from personal_lead_priority import personal_lead_rows

BOOK = os.getenv("NBA_SHEET_ID", "1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI")
MAIL_BOOK = os.getenv("CSS_SHEET_ID", "1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY")
FIELDS = ["Rank", "Priority", "Score", "Source", "Record ID", "Institution",
          "Customer", "Project ID", "Issue", "Next Action", "Due/Event Date",
          "Verification", "Source Tab", "Snapshot Date"]


def fetch(api, book, tab, bound):
    # Retry only idempotent reads and only transient HTTP statuses.
    for attempt in range(3):
        try:
            result = api.values().get(spreadsheetId=book, range=f"'{tab}'!A1:{bound}",
                                      valueRenderOption="FORMATTED_VALUE").execute()
            break
        except HttpError as exc:
            status = int(exc.resp.status)
            if status not in (429, 500, 502, 503, 504) or attempt == 2:
                raise RuntimeError(f"NBA_SOURCE_READ_FAILED status={status} attempts={attempt+1}") from None
            print(f"NBA_SOURCE_READ_RETRY status={status} attempt={attempt+1}", flush=True)
            time.sleep(2 ** attempt)
    matrix = result.get("values", [])
    if not matrix:
        raise ValueError(f"Source tab empty: {tab}")
    names = matrix[0]
    return [dict(zip(names, (row + [""] * len(names))[:len(names)])) for row in matrix[1:]]


def build_candidates(css, leads, mail, today):
    values = css_rows(css, today) + personal_lead_rows(leads, today) + mail_rows(mail)
    unique = {}
    for row in values:
        source, record_id = str(row.get("Source", "")).strip(), str(row.get("Record ID", "")).strip()
        if not source or not record_id:
            continue
        identity = (source.upper(), record_id.upper())
        if identity not in unique or int(row["Score"]) > int(unique[identity]["Score"]):
            unique[identity] = row
    ranked = sorted(unique.values(), key=lambda r: (-int(r["Score"]), r["Source"], r["Record ID"]))
    result = []
    for idx, item in enumerate(ranked, 1):
        result.append([idx, item.get("Priority", ""), int(item.get("Score", 0)),
            item["Source"], item["Record ID"], item.get("Institution", ""),
            item.get("Customer", ""), item.get("Project ID", ""), item.get("Issue", ""),
            item.get("Action", ""), item.get("Due Date", ""), item.get("Verification", ""),
            item.get("Source Tab", ""), today.isoformat()])
    return result


def source_rows(metadata, title):
    """Use native grid capacity, never a stale row cap, for completeness gates.

    A missing/unbounded tab cannot be interpreted as a complete Lead audit.
    Keep the 10,000 row safety limit until a separately reviewed pagination
    design exists; do not silently truncate at a lower historical default.
    """
    sheets = metadata.get("sheets")
    if not isinstance(sheets, list):
        raise ValueError("NBA_SOURCE_GRID_METADATA_UNAVAILABLE")
    matches = [s.get("properties") or {} for s in sheets
               if (s.get("properties") or {}).get("title") == title]
    if len(matches) != 1:
        raise ValueError("NBA_SOURCE_TAB_MISSING_OR_AMBIGUOUS")
    grid = matches[0].get("gridProperties") or {}
    count = grid.get("rowCount")
    if type(count) is not int or count < 1 or count > 10000:
        raise ValueError("NBA_SOURCE_GRID_SIZE_UNVERIFIED")
    return count


def full_lead_id_parity(leads, sf):
    """Count all populated rows; never log private Lead IDs."""
    def collect(rows, key):
        populated = [r for r in rows if any(str(v or "").strip() for v in r.values())]
        ids = [str(r.get(key) or "").strip().upper() for r in populated]
        nonempty = [i for i in ids if i]
        unique = set(nonempty)
        return unique, len(populated), len(ids)-len(nonempty), len(nonempty)-len(unique)

    audited, audit_rows, audit_blank, audit_duplicates = collect(leads, "Lead ID")
    latest, source_rows_count, source_blank, source_duplicates = collect(sf, "SFDC Lead ID")
    equal = bool(latest) and audited == latest
    return {
        "source_rows": source_rows_count, "audit_rows": audit_rows,
        "source_ids": len(latest), "audit_ids": len(audited),
        "source_only": len(latest-audited), "audit_only": len(audited-latest),
        "source_blank_ids": source_blank, "audit_blank_ids": audit_blank,
        "source_duplicate_ids": source_duplicates, "audit_duplicate_ids": audit_duplicates,
        "id_sets_equal": equal,
        "valid": equal and not any((source_blank, audit_blank, source_duplicates, audit_duplicates)),
    }


def lead_pool_drift(expected, observed):
    """Compare current generated Lead membership and evidence, aggregate only."""
    if not observed or observed[0][:9] != FIELDS[3:12]:
        return {"state":"POOL_SCHEMA_UNVERIFIED"}
    valid = {"NO_PERSONAL_OUTBOUND_EVIDENCE", "SENT_BEFORE_LEAD_ONLY"}
    def collect(rows, source_col, id_col, status_col):
        result = {}
        invalid = duplicates = 0
        for row in rows:
            def cell(i):
                return str(row[i] or "").strip().upper() if len(row)>i else ""
            if cell(source_col) != "LEAD":
                continue
            ident, status = cell(id_col), cell(status_col)
            if not ident or status not in valid:
                invalid += 1
                continue
            if ident in result:
                duplicates += 1
                continue
            result[ident] = status
        return result, invalid, duplicates
    wanted, ei, ed = collect(expected, 3, 4, 11)
    actual, ai, ad = collect(observed[1:], 0, 1, 8)
    missing = wanted.keys() - actual.keys()
    extra = actual.keys() - wanted.keys()
    mismatch = sum(wanted[k] != actual[k] for k in wanted.keys() & actual.keys())
    # Aggregate cohort attribution only: never log Lead identifiers or infer a cause.
    missing_by_status = {status: sum(wanted[k] == status for k in missing)
                         for status in sorted(valid)}
    extra_by_status = {status: sum(actual[k] == status for k in extra)
                       for status in sorted(valid)}
    equal = not any((missing, extra, mismatch, ei, ed, ai, ad))
    return {"state":"MATCH_OBSERVED" if equal else "DRIFT_REVIEW",
            "expected_lead_ids":len(wanted),"observed_lead_ids":len(actual),
            "missing":len(missing),"extra":len(extra),"mail_status_mismatch":mismatch,
            "missing_by_mail_status":missing_by_status,"extra_by_mail_status":extra_by_status,
            "expected_invalid":ei,"expected_duplicates":ed,
            "observed_invalid":ai,"observed_duplicates":ad}


def lead_only_preservation_preview(expected, observed, blocked, capacity):
    """Missing-only counterfactual; never return row payloads or authorize writes.

    Existing business fields remain untouched, even when the current score
    differs from fresh eligibility. Rank movement is explicitly reported.
    """
    if not observed or observed[0][:14]!=FIELDS:
        raise ValueError("NBA_PRESERVATION_SCHEMA")
    def key(row):
        return (str(row[3]).strip().upper(),str(row[4]).strip().upper())
    def score(row):
        value=str(row[2]).strip()
        if not re.fullmatch(r"[0-9]+",value):
            raise ValueError("NBA_PRESERVATION_SCORE")
        return int(value)
    old={}
    rows=[]
    for row in observed[1:]:
        if not any(str(v if v is not None else "").strip() for v in row[:14]):
            continue
        if len(row)<14:
            raise ValueError("NBA_PRESERVATION_ROW_SHAPE")
        row=list(row[:14])
        k=key(row)
        if not all(k) or k in old or k in blocked:
            raise ValueError("NBA_PRESERVATION_KEY_OR_DECISION")
        if str(row[0]).strip()!=str(len(rows)+1):
            raise ValueError("NBA_PRESERVATION_RANK")
        score(row)
        old[k]=row
        rows.append(row)
    if not rows:
        raise ValueError("NBA_PRESERVATION_EMPTY")
    wanted={}
    for row in expected:
        if len(row)!=14 or key(row)[0]!="LEAD" or not key(row)[1] or key(row) in wanted or key(row) in blocked:
            raise ValueError("NBA_PRESERVATION_EXPECTED_KEY")
        score(row)
        if row[11] not in {"NO_PERSONAL_OUTBOUND_EVIDENCE","SENT_BEFORE_LEAD_ONLY"}:
            raise ValueError("NBA_PRESERVATION_EXPECTED_STATUS")
        wanted[key(row)]=row
    existing_leads={k for k in old if k[0]=="LEAD"}
    missing=set(wanted)-existing_leads
    extra=existing_leads-set(wanted)
    common=existing_leads&set(wanted)
    status_diff=sum(old[k][11]!=wanted[k][11] for k in common)
    score_diff=sum(score(old[k])!=score(wanted[k]) for k in common)
    priority_diff=sum(old[k][1]!=wanted[k][1] for k in common)
    # Do not reorder old ties or repair old business fields implicitly.
    if any(score(a)<score(b) for a,b in zip(rows,rows[1:])):
        raise ValueError("NBA_PRESERVATION_SCORE_ORDER")
    additions=sorted((list(wanted[k]) for k in missing),
                     key=lambda r:(-score(r),str(r[3]),str(r[4])))
    # Stable merge by score: for existing ties, preserve their relative order;
    # order a new item by the normal source/ID tie break where possible.
    def order(r):return (-score(r),str(r[3]),str(r[4]))
    proposed=list(rows)
    for addition in additions:
        pos=next((i for i,row in enumerate(proposed) if order(addition)<order(row)),len(proposed))
        proposed.insert(pos,addition)
    if len(proposed)+1>capacity:
        raise ValueError("NBA_PRESERVATION_CAPACITY")
    newkeys=[key(r) for r in proposed]
    if [k for k in newkeys if k in old]!=list(old):
        raise ValueError("NBA_PRESERVATION_EXISTING_ORDER")
    rank_changes=sum(str(old[k][0]).strip()!=str(i) for i,k in enumerate(newkeys,1) if k in old)
    nonlead_rank_changes=sum(str(old[k][0]).strip()!=str(i) for i,k in enumerate(newkeys,1) if k in old and k[0]!="LEAD")
    return {"existing_rows":len(rows),"projected_rows":len(proposed),
            "expected_leads":len(wanted),"existing_leads":len(existing_leads),
            "missing":len(missing),"extra":len(extra),"mail_status_changes":status_diff,
            "score_refresh_candidates":score_diff,"priority_refresh_candidates":priority_diff,
            "existing_rank_changes":rank_changes,"nonlead_rank_changes":nonlead_rank_changes,
            "nonlead_preserved":sum(k[0]!="LEAD" for k in old),
            "existing_relative_order_preserved":True,
            "missing_priority_counts":{p:sum(wanted[k][1]==p for k in missing) for p in ("P0","P1","P2")},
            "membership_only_candidate":len(missing)==2 and not extra and not status_diff,
            "full_refresh_equivalent":not any((extra,status_diff,score_diff,priority_diff)),
            "writer_authorized":False,"formula_engine_verified":False,"source_writes":0,"target_writes":0}


def preview_decision_keys(checks,decisions):
    """Ignore only unbound FALSE/default padding, never a checked orphan."""
    def up(v):return str(v if v is not None else "").strip().upper()
    seen=set()
    blocked=set()
    padding=0
    for r in checks:
        k=(up(r["Source"]),up(r["Record ID"]))
        state=up(r["완료 체크"])
        if not any(k) and state in {"","FALSE","0"}:
            padding+=1
            continue
        if not all(k) or k in seen:
            raise ValueError("NBA_PRESERVATION_DECISION_KEY")
        if state not in {"","FALSE","0","TRUE","1","DONE","YES"}:
            raise ValueError("NBA_PRESERVATION_DECISION_STATE")
        seen.add(k)
        if state in {"TRUE","1","DONE","YES"}:blocked.add(k)
    for r in decisions:
        ident=up(r["Lead ID"])
        if up(r["Decision"]) in {"DONE","CLOSED","EXCLUDED","SKIP","RESOLVED"}:
            if not ident:raise ValueError("NBA_PRESERVATION_DECISION_KEY")
            blocked.add(("LEAD",ident))
    return blocked,{"populated_checkbox_keys":len(seen),"unbound_false_padding":padding}


def preview_pool_formulas(matrix,rows,checkbox_capacity):
    """Confirm existing O:P row-relative formula pattern; no engine attestation."""
    if not matrix or matrix[0][:2]!=["완료 체크","출처별 남은 순번"]:
        raise ValueError("NBA_PRESERVATION_FORMULA_SCHEMA")
    if len(matrix)<rows+1:
        raise ValueError("NBA_PRESERVATION_FORMULA_RANGE")
    caps=set()
    for r in range(2,rows+2):
        values=matrix[r-1]
        if len(values)!=2:raise ValueError("NBA_PRESERVATION_FORMULA_RANGE")
        o,p=values
        pattern=(r'=IF\(E'+str(r)+r'="","",COUNTIFS\(\'NBA Decision Checkboxes\'!\$A\$2:\$A\$(\d+),D'+str(r)
                 +r',\'NBA Decision Checkboxes\'!\$B\$2:\$B\$\1,E'+str(r)
                 +r',\'NBA Decision Checkboxes\'!\$C\$2:\$C\$\1,TRUE\)>0\)')
        match=re.fullmatch(pattern,o) if isinstance(o,str) else None
        expected=f'=IF(E{r}="","",IF(O{r},9999,COUNTIFS($D$2:D{r},D{r},$O$2:O{r},FALSE)))'
        if not match or int(match[1])<checkbox_capacity or p!=expected:
            raise ValueError("NBA_PRESERVATION_FORMULA_PATTERN")
        caps.add(int(match[1]))
    if len(caps)!=1:raise ValueError("NBA_PRESERVATION_FORMULA_PATTERN")
    return {"projected_formula_rows":rows,"checkbox_formula_bound":next(iter(caps)),
            "row_relative_pattern_verified":True,"formula_engine_verified":False}


def preview_lead_only(api):
    """Dedicated read-only path; no CSS/Mail candidate rebuild or write API."""
    def snapshot():
        meta=api.get(spreadsheetId=BOOK,fields="spreadsheetId,sheets(properties(title,gridProperties(rowCount)))").execute()
        if meta.get("spreadsheetId")!=BOOK:
            raise ValueError("NBA_PRESERVATION_BOOK")
        ranges={"Lead My Sent Audit":"T","SFDC Email Leads Raw":"W","NBA Action Pool":"P",
                "NBA Decision Checkboxes":"C","Lead Decision Ledger":"G",
                "Automation Health":"D","Lead My First Contact":"A","Lead My Prior Contact":"A"}
        data={}
        for name,last in ranges.items():
            bound=source_rows(meta,name)
            rows=api.values().get(spreadsheetId=BOOK,range=f"'{name}'!A1:{last}{bound}",
                valueRenderOption="FORMATTED_VALUE").execute().get("values",[])
            if len(rows)>bound or not rows or any(len(r)>ord(last)-64 for r in rows):
                raise ValueError("NBA_PRESERVATION_BOUNDS")
            data[name]=rows
        data["POOL_FORMULAS"]=api.values().get(spreadsheetId=BOOK,
            range=f"'NBA Action Pool'!O1:P{source_rows(meta,'NBA Action Pool')}",
            valueRenderOption="FORMULA").execute().get("values",[])
        return meta,data
    meta,data=snapshot()
    today=kst_business_date()
    def dicts(name,required):
        table=data[name]
        if len(set(table[0]))!=len(table[0]) or not set(required)<=set(table[0]):
            raise ValueError("NBA_PRESERVATION_SCHEMA")
        return [dict(zip(table[0],list(r)+[""]*len(table[0]))) for r in table[1:] if any(str(v or "").strip() for v in r)]
    leads=dicts("Lead My Sent Audit",("Lead ID","Latest QQ Outbound Checked"))
    sf=dicts("SFDC Email Leads Raw",("SFDC Lead ID",))
    if not full_lead_id_parity(leads,sf)["valid"]:
        raise ValueError("NBA_PRESERVATION_SOURCE_PARITY")
    health=[r for r in data["Automation Health"][1:] if r and r[0]=="Lead My Sent Audit"]
    if len(health)!=1 or len(health[0])<3 or health[0][2]!="PASS_VERIFIED":
        raise ValueError("NBA_PRESERVATION_HEALTH")
    stamps={str(r["Latest QQ Outbound Checked"]).strip() for r in leads}
    if len(stamps)!=1:
        raise ValueError("NBA_PRESERVATION_FRESHNESS")
    stamp=datetime.fromisoformat(next(iter(stamps)).replace("Z","+00:00"))
    if stamp.tzinfo is None or abs((datetime.now(timezone.utc)-stamp).total_seconds())>72*3600:
        raise ValueError("NBA_PRESERVATION_FRESHNESS")
    checks=dicts("NBA Decision Checkboxes",("Source","Record ID","완료 체크"))
    decisions=dicts("Lead Decision Ledger",("Lead ID","Decision"))
    def up(v):return str(v).strip().upper()
    blocked,decision_summary=preview_decision_keys(checks,decisions)
    expected=[r for r in build_candidates([],leads,[],today) if (up(r[3]),up(r[4])) not in blocked]
    report=lead_only_preservation_preview(expected,data["NBA Action Pool"],blocked,source_rows(meta,"NBA Action Pool"))
    report["decision_summary"]=decision_summary
    report["formula_pattern"]=preview_pool_formulas(data["POOL_FORMULAS"],report["projected_rows"],
                                                    source_rows(meta,"NBA Decision Checkboxes"))
    for label,tab,state in (("first","Lead My First Contact","NO_PERSONAL_OUTBOUND_EVIDENCE"),
                           ("prior","Lead My Prior Contact","SENT_BEFORE_LEAD_ONLY")):
        observed=dicts(tab,("Lead ID",))
        ids=[up(r["Lead ID"]) for r in observed]
        if not all(ids) or len(ids)!=len(set(ids)):raise ValueError("NBA_PRESERVATION_VIEW_KEY")
        want={up(r[4]) for r in expected if r[11]==state}
        report[label+"_view"]={"current":len(ids),"expected_after_membership_repair":len(want),
                "missing":len(want-set(ids)),"extra":len(set(ids)-want),
                "capacity_ok":len(want)+1<=source_rows(meta,tab),
                "formula_engine_verified":False}
    if (meta,data)!=snapshot() or today!=kst_business_date():
        raise ValueError("NBA_PRESERVATION_SNAPSHOT_CHANGED")
    report["repeated_snapshots_equal"]=True
    return report


def kst_business_date(now=None):
    """Use the same KST business day as the Lead view preview, not runner local time."""
    clock = datetime.now(timezone.utc) if now is None else now
    if clock.tzinfo is None or clock.utcoffset() is None:
        raise ValueError("NBA_BUSINESS_CLOCK_UNVERIFIED")
    return clock.astimezone(timezone(timedelta(hours=9))).date()


def sync(api, dry_run=True):
    today = kst_business_date()
    metadata = api.get(
        spreadsheetId=BOOK,
        fields="sheets(properties(title,gridProperties(rowCount)))",
    ).execute()
    leads = fetch(api, BOOK, "Lead My Sent Audit",
                  "T" + str(source_rows(metadata, "Lead My Sent Audit")))
    sf = fetch(api, BOOK, "SFDC Email Leads Raw",
               "W" + str(source_rows(metadata, "SFDC Email Leads Raw")))
    # Fail closed if the personal audit is stale or does not cover the latest
    # report: avoid publishing false "never contacted" first-email tasks.
    parity = full_lead_id_parity(leads, sf)
    print("NBA_FULL_LEAD_ID_PARITY=" + json.dumps(parity, sort_keys=True), flush=True)
    if not parity["valid"]:
        raise ValueError("Personal sent audit IDs do not match latest SFDC Lead Report or row integrity failure")
    # Health is a label/value ledger rather than a conventional table.
    state_matrix = api.values().get(spreadsheetId=BOOK,
        range="'Automation Health'!A1:D40", valueRenderOption="FORMATTED_VALUE"
        ).execute().get("values", [])
    status = next((r for r in state_matrix if r and r[0] == "Lead My Sent Audit"), None)
    if not status or len(status)<3 or status[2]!="PASS_VERIFIED":
        raise ValueError("Personal sent audit health is not verified")
    time_values = [str(r.get("Latest QQ Outbound Checked","")).strip() for r in leads]
    if not time_values or any(t!=time_values[0] for t in time_values):
        raise ValueError("Personal QQ freshness timestamp missing or inconsistent")
    try:
        last_qq = datetime.fromisoformat(time_values[0].replace("Z","+00:00"))
    except ValueError as exc:
        raise ValueError("Personal QQ freshness timestamp malformed") from exc
    if last_qq.tzinfo is None or abs((datetime.now(timezone.utc)-last_qq).total_seconds())>72*3600:
        raise ValueError("Personal QQ outbound audit stale")
    css = fetch(api, BOOK, "BI Followup Unified",
                "W" + str(source_rows(metadata, "BI Followup Unified")))
    mail = fetch(api, MAIL_BOOK, "BI Unanswered Triage", "U1200")
    rows = build_candidates(css, leads, mail, today)
    # Protect durable decisions: NEVER requeue a checked or explicitly
    # excluded record on the next pool refresh.
    checkbox_matrix = api.values().get(spreadsheetId=BOOK,
        range="'NBA Decision Checkboxes'!A1:C" +
              str(source_rows(metadata, "NBA Decision Checkboxes")),
        valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    if not checkbox_matrix or checkbox_matrix[0][:2] != ["Source","Record ID"]:
        raise ValueError("Persistent decision checkbox ledger unavailable")
    completed = {(str(x[0]).strip().upper(),str(x[1]).strip().upper())
                 for x in checkbox_matrix[1:] if len(x)>2 and
                 str(x[2]).strip().upper() in {"TRUE","1","DONE","YES"}}
    decision_rows = fetch(api, BOOK, "Lead Decision Ledger",
                          "G" + str(source_rows(metadata, "Lead Decision Ledger")))
    blocked = {"DONE","CLOSED","EXCLUDED","SKIP","RESOLVED"}
    excluded = {("LEAD",str(x.get("Lead ID","")).strip().upper())
                for x in decision_rows
                if str(x.get("Decision","")).strip().upper() in blocked}
    rows = [x for x in rows if (str(x[3]).upper(),str(x[4]).upper())
            not in completed|excluded]
    contacted = {str(r.get("Lead ID", "")).strip().upper() for r in leads
                 if str(r.get("My Mail Status", "")).strip().upper()
                 == "SENT_AFTER_LEAD_CONFIRMED"}
    leaks = [r[4] for r in rows if r[3] == "LEAD" and str(r[4]).upper() in contacted]
    if leaks:
        # Public CI logs must not reveal private SFDC Lead identifiers.
        raise ValueError("CONFIRMED_SENT_LEAD_REENTRY_BLOCKED_COUNT_" + str(len(leaks)))
    # Re-rank after excluded/checked records have been removed.
    for index, item in enumerate(rows, 1):
        item[0] = index
    grid = source_rows(metadata, "NBA Action Pool")
    if not rows or len(rows) + 1 > grid:
        raise ValueError(f"Unsafe candidate count={len(rows)} exceeds pool capacity={grid}")
    if dry_run:
        print(f"NBA_POOL_DRY_RUN={len(rows)} GRID={grid}")
        try:
            observed = api.values().get(spreadsheetId=BOOK,
                range=f"'NBA Action Pool'!D1:L{grid}",
                valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
            drift = lead_pool_drift(rows, observed)
        except Exception:
            # Diagnostic-only read: do not log arbitrary API payload or IDs.
            drift = {"state":"POOL_READ_UNAVAILABLE"}
        print("NBA_LEAD_POOL_DRIFT="+json.dumps(drift,sort_keys=True),flush=True)
        return len(rows)
    # One values batch update: never clear the active pool before its replacement is ready.
    # Blank stale A:N tail in the same request; leave O:P and checkbox ledger untouched.
    replacement = rows + [[""] * len(FIELDS) for _ in range(grid - 1 - len(rows))]
    api.values().batchUpdate(
        spreadsheetId=BOOK,
        body={"valueInputOption":"RAW","data":[{
            "range":f"'NBA Action Pool'!A2:N{grid}",
            "values":replacement,
        }]},
    ).execute()
    # Read back the actual stable Source/Record ID pairs before reporting PASS.
    observed = api.values().get(spreadsheetId=BOOK,
        range=f"'NBA Action Pool'!D2:E{len(rows)+1}",
        valueRenderOption="FORMATTED_VALUE").execute().get("values", [])
    expected_keys = [(str(r[3]).strip().upper(),str(r[4]).strip().upper()) for r in rows]
    actual_keys = [(str(r[0]).strip().upper(),str(r[1]).strip().upper())
                   for r in observed if len(r)>=2 and str(r[0]).strip()]
    if actual_keys != expected_keys:
        raise ValueError("NBA pool readback mismatched candidate stable IDs")
    lead_first = sum(r[3]=="LEAD" and r[11]=="NO_PERSONAL_OUTBOUND_EVIDENCE" for r in rows)
    lead_prior = sum(r[3]=="LEAD" and r[11]=="SENT_BEFORE_LEAD_ONLY" for r in rows)
    print(f"NBA_POOL_UPDATED={len(rows)} DECISIONS_UNCHANGED=true "
          f"PERSONAL_LEAD_FIRST={lead_first} PERSONAL_LEAD_PRIOR_ONLY={lead_prior} "
          "READBACK_VERIFIED=true")
    return len(rows)


def main():
    if sys.argv[1:]==["--lead-only-preview"]:
        from google.oauth2 import service_account
        import base64
        raw=os.environ["NBA_GOOGLE_SERVICE_ACCOUNT_JSON"]
        try:cfg=json.loads(raw)
        except ValueError:cfg=json.loads(base64.b64decode(raw))
        api=build("sheets","v4",credentials=service_account.Credentials.from_service_account_info(
            cfg,scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"]),
            cache_discovery=False).spreadsheets()
        try:
            print("NBA_LEAD_ONLY_PREVIEW="+json.dumps(preview_lead_only(api),sort_keys=True),flush=True)
        except Exception as exc:
            print("NBA_LEAD_ONLY_PREVIEW_HOLD="+type(exc).__name__,flush=True)
            raise SystemExit(2) from None
        return
    if sys.argv[1:]:raise ValueError("NBA_UNSUPPORTED_ARGUMENT")
    sync(auth(), dry_run=os.getenv("NBA_DRY_RUN", "true").lower() != "false")


if __name__ == "__main__":
    main()
