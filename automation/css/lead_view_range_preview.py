#!/usr/bin/env python3
"""Read-only plan for eight generated Lead views; never write or send mail."""
import base64
import datetime as dt
import json
import os
import re
from collections import Counter
from personal_lead_priority import personal_lead_rows

BOOK = "1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI"
SOURCE = "Lead My Sent Audit"
VIEWS = {
    "Lead My Never Sent": ("never", 20),
    "Lead My Unsent With Description": ("present", 20),
    "Lead My Unsent No Description": ("missing", 20),
    "Lead Description Present": ("present", 13),
    "Lead Description Missing": ("missing", 13),
    "Lead My First Contact": ("first", 20),
    "Lead My Prior Contact": ("prior", 20),
    "Lead My Qualified Excluded": ("qualified", 20),
}
CLOSED = {"QUALIFIED", "CONVERTED", "CLOSED", "UNQUALIFIED"}
BLOCKED = {"DONE", "CLOSED", "EXCLUDED", "SKIP", "RESOLVED"}
SOURCE_REF = re.compile(r"('Lead My Sent Audit'![A-T]2:[A-T])650\b")

def cell(row, col):
    return str(row[col] if len(row) > col and row[col] is not None else "").strip()

def keyed(rows, col=0):
    keys = [cell(r, col) for r in rows[1:] if any(str(v or "").strip() for v in r)]
    if any(not k for k in keys) or len(set(keys)) != len(keys):
        raise ValueError("VIEW_ID_INTEGRITY_HOLD")
    return set(keys)

def proposed_formula(formula):
    # The formula itself is not executed by this tool. Only exact source
    # ranges with the known stale cap are transformed; all other references
    # must be reviewed, not silently rewritten.
    if not isinstance(formula, str) or not formula.startswith("=IFERROR("):
        raise ValueError("VIEW_FORMULA_SHAPE_HOLD")
    updated, count = SOURCE_REF.subn(r"\1", formula)
    if not count or updated.count("'Lead My Sent Audit'!") != count:
        raise ValueError("VIEW_FORMULA_SOURCE_SCOPE_HOLD")
    if "!" in updated.replace("'Lead My Sent Audit'!", ""):
        raise ValueError("VIEW_FORMULA_OTHER_SOURCE_HOLD")
    return updated

def plan(audit, raw, decisions, checkboxes, views, today):
    ids = keyed(audit)
    if not raw or "SFDC Lead ID" not in raw[0]:
        raise ValueError("SFDC_SCHEMA_HOLD")
    if ids != keyed(raw, raw[0].index("SFDC Lead ID")):
        raise ValueError("SOURCE_ID_PARITY_HOLD")
    if not decisions or decisions[0][:2] != ["Lead ID", "Decision"]:
        raise ValueError("DECISION_SCHEMA_HOLD")
    if not checkboxes or checkboxes[0][:2] != ["Source", "Record ID"]:
        raise ValueError("CHECKBOX_SCHEMA_HOLD")
    blocked = {cell(r, 0).upper() for r in decisions[1:] if cell(r, 1).upper() in BLOCKED}
    blocked |= {cell(r, 1).upper() for r in checkboxes[1:] if cell(r, 0).upper() == "LEAD"
                and cell(r, 2).upper() in {"TRUE", "1", "DONE", "YES"}}
    records = [dict(zip(audit[0], list(r)+[""]*len(audit[0]))) for r in audit[1:] if cell(r, 0)]
    eligible = personal_lead_rows(records, today)
    first = {r["Record ID"] for r in eligible if r["Verification"] == "NO_PERSONAL_OUTBOUND_EVIDENCE"
             and r["Record ID"].upper() not in blocked}
    prior = {r["Record ID"] for r in eligible if r["Verification"] == "SENT_BEFORE_LEAD_ONLY"
             and r["Record ID"].upper() not in blocked}
    never = {r["Lead ID"] for r in records if r["My Mail Status"] == "NO_PERSONAL_OUTBOUND_EVIDENCE"}
    present = {r["Lead ID"] for r in records if r["Lead ID"] in never and r["Description Class"] == "PRESENT"}
    missing = {r["Lead ID"] for r in records if r["Lead ID"] in never and r["Description Class"] == "MISSING"}
    if present & missing or present | missing != never:
        raise ValueError("DESCRIPTION_PARTITION_HOLD")
    qualified = {r["Lead ID"] for r in records if r["My Mail Status"] != "SENT_AFTER_LEAD_CONFIRMED"
                 and (str(r["Lead Status"]).strip().upper() in CLOSED or str(r["Opportunity ID"]).strip())}
    expected = dict(never=never, present=present, missing=missing, first=first, prior=prior, qualified=qualified)
    results = {}
    for name, (kind, width) in VIEWS.items():
        formula, rows, capacity, columns = views[name]
        proposed = proposed_formula(formula)
        actual = keyed(rows)
        target = expected[kind]
        # Contact views also need a policy-aligned formula; a range-only
        # replacement would not implement the NBA 365-day / decision rules.
        policy_hold = kind in {"first", "prior", "qualified"}
        results[name] = {
            "formula_range_proposal": proposed if not policy_hold else None,
            "current_count": len(actual), "expected_count": len(target),
            "missing": len(target-actual), "extra": len(actual-target),
            "capacity_ok": capacity >= len(target)+1 and columns >= width,
            "policy_hold": policy_hold,
        }
    return {"source_count": len(ids), "first_contact": len(first), "prior_contact": len(prior),
            "views": results, "source_writes": 0, "target_writes": 0,
            "status": "READ_ONLY_PLAN_NOT_APPLIED"}

def main():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    raw = os.environ["NBA_GOOGLE_SERVICE_ACCOUNT_JSON"]
    try:
        cfg = json.loads(raw)
    except ValueError:
        cfg = json.loads(base64.b64decode(raw))
    creds = service_account.Credentials.from_service_account_info(
        cfg, scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    api = build("sheets", "v4", credentials=creds, cache_discovery=False).spreadsheets()
    def snapshot():
        meta = api.get(spreadsheetId=BOOK, fields="sheets.properties(title,gridProperties(rowCount,columnCount))").execute()
        grids = {x["properties"]["title"]: x["properties"]["gridProperties"] for x in meta["sheets"]}
        def read(name, width, mode="FORMATTED_VALUE", formula=False):
            limit = grids[name]["rowCount"]
            if not 1 <= limit <= 10000:
                raise ValueError("GRID_LIMIT_HOLD")
            rng = "'"+name+"'!"+("A2" if formula else "A1:"+width+str(limit))
            return api.values().get(spreadsheetId=BOOK, range=rng, valueRenderOption=mode).execute().get("values", [])
        views = {}
        for name, (_, width) in VIEWS.items():
            formula = read(name, "A", "FORMULA", True)
            views[name] = (cell(formula[0],0) if formula else "", read(name, "T" if width == 20 else "M"),
                           grids[name]["rowCount"], grids[name]["columnCount"])
        return (read(SOURCE, "T"), read("SFDC Email Leads Raw", "W"),
                read("Lead Decision Ledger", "G"), read("NBA Decision Checkboxes", "C", "UNFORMATTED_VALUE"), views)
    first = snapshot()
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    report = plan(*first, today)
    if first != snapshot():
        raise ValueError("SOURCE_OR_TARGET_CHANGED_HOLD")
    report["repeat_equal"] = True
    print("LEAD_VIEW_RANGE_PREVIEW "+json.dumps(report, sort_keys=True), flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("LEAD_VIEW_RANGE_HOLD "+type(exc).__name__, flush=True)
        raise SystemExit(2) from None
