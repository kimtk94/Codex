#!/usr/bin/env python3
"""Read-only annual Revenue bridge preview; not official issue dates or acceptance."""
import datetime as dt
import json
import os
import re
from revenue_net_vat_publish import (
    ALLOWED, NOTICE, REPLY, cell, extract, issue_month, net_won, build,
)

YEAR = "2026"
FIRST = "2026-10"
MONTH = re.compile(r"20[0-9]{2}-(?:0[1-9]|1[0-2])")
INVOICE = re.compile(r"209126[0-9]{6}")
BASE_HEADER = ["Invoice No", "Year-Month", "Issued At",
               "Revenue KRW (Tax Invoice)"]
SERVICE_HEADER = ["Invoice Number", "Invoice Month", "Institution",
                  "Service (8 groups)", "Original L4", "Revenue KRW"]
BASE_NET = "Net Revenue KRW (VAT excl; per invoice)"
SERVICE_NET = "Net Revenue KRW (VAT excl)"
NET_HEADER = ["Month", "Issued Invoice Gross KRW (VAT incl)",
              "Issued Net Revenue KRW (VAT excl)",
              "Issued Net Revenue kUSD @1500", "Issued Invoice Count"]
READS = (
    ("destination", "Revenue Invoice Base", "A:N"),
    ("destination", "BI Service 8 Fact", "A:K"),
    ("source", "CSS Tax Invoice Extract", "A:L"),
    ("destination", "BI Revenue Lifecycle Monthly", "A:Q"),
    ("destination", "BI Revenue Net VAT Monthly", "A:I"),
)


def integer(raw):
    if isinstance(raw, bool):
        raise ValueError("NONINTEGER_AMOUNT")
    text = str(raw).strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError("NONINTEGER_AMOUNT")
    return int(text)


def historic_index(rows, header, gross_col, net_col, net_header):
    if not rows or rows[0][:len(header)] != header or cell(rows[0], net_col) != net_header:
        raise ValueError("LEGACY_SCHEMA_MISMATCH")
    index = {}
    for row in rows[1:]:
        key = cell(row, 0)
        if not key:
            if any(cell(row, i) for i in range(len(row))):
                raise ValueError("UNKEYED_LEGACY_ROW")
            continue
        month = cell(row, 1)
        if not MONTH.fullmatch(month):
            raise ValueError("INVALID_LEGACY_MONTH")
        if key in index:
            raise ValueError("DUPLICATE_LEGACY_INVOICE")
        gross, net = integer(cell(row, gross_col)), integer(cell(row, net_col))
        if net != net_won(gross):
            raise ValueError("LEGACY_VAT_MISMATCH")
        index[key] = (month, gross, net)
    return index


def recent_index(rows):
    if not rows or cell(rows[0], 0) != "invoice_number":
        raise ValueError("EXTRACT_SCHEMA_MISMATCH")
    index = {}
    for row in rows[1:]:
        key = cell(row, 0)
        if (not INVOICE.fullmatch(key) or cell(row, 10) not in ALLOWED
                or REPLY.match(cell(row, 6)) or not NOTICE.match(cell(row, 6))):
            continue
        month = issue_month(cell(row, 7))
        if not FIRST <= month <= "2026-12":
            continue
        amount = integer(cell(row, 1))
        parsed = extract(cell(row, 5))
        if not parsed or parsed[0] != key or parsed[4] != amount or not cell(row, 8):
            raise ValueError("EXTRACT_ID_AMOUNT_UID_MISMATCH")
        if key in index:
            raise ValueError("DUPLICATE_RECENT_INVOICE")
        index[key] = (month, amount, net_won(amount))
    if not index:
        raise ValueError("RECENT_SCOPE_EMPTY")
    return index


def totals(index):
    return {"count": len(index), "gross_krw": sum(r[1] for r in index.values()),
            "net_krw": sum(r[2] for r in index.values())}


def monthly(index):
    return {month: totals({key: r for key, r in index.items() if r[0] == month})
            for month in sorted({r[0] for r in index.values()})}


def canon(rows):
    if not rows or rows[0][:5] != NET_HEADER:
        raise ValueError("NET_SCHEMA_MISMATCH")
    result = {}
    for row in rows[1:]:
        m = cell(row, 0)
        if not MONTH.fullmatch(m) or m in result:
            raise ValueError("NET_MONTH_INVALID_OR_DUPLICATE")
        result[m] = (integer(cell(row, 1)), integer(cell(row, 2)), integer(cell(row, 4)))
    return result


def preview(base_rows, service_rows, extract_rows, lifecycle_rows, net_rows):
    base = historic_index(base_rows, BASE_HEADER, 3, 13, BASE_NET)
    service = historic_index(service_rows, SERVICE_HEADER, 5, 10, SERVICE_NET)
    recent = recent_index(extract_rows)
    expected = canon(build(extract_rows, lifecycle_rows, dt.datetime.now(dt.timezone.utc)))
    observed = canon(net_rows)
    if expected != observed:
        raise ValueError("CANONICAL_NET_PARITY_FAILED")
    for month, values in monthly(recent).items():
        if observed.get(month) != (values["gross_krw"], values["net_krw"], values["count"]):
            raise ValueError("RECENT_ID_PARITY_FAILED")
    prior = {key: row for key, row in base.items() if "2026-01" <= row[0] < FIRST}
    service_prior = {key: row for key, row in service.items() if "2026-01" <= row[0] < FIRST}
    if not prior or prior != service_prior:
        raise ValueError("PRIOR_BASE_SERVICE_PARITY_FAILED")
    if set(prior) & set(recent):
        raise ValueError("CROSS_PERIOD_ID_OVERLAP")
    for index in (base, service):
        for key, row in index.items():
            if FIRST <= row[0] <= "2026-12" and recent.get(key) != row:
                raise ValueError("LEGACY_RECENT_ID_OR_AMOUNT_CONFLICT")
    merged = dict(prior, **recent)
    old_year = {key: row for key, row in service.items() if row[0].startswith(YEAR + "-")}
    old_other = {key: row for key, row in service.items() if not row[0].startswith(YEAR + "-")}
    missing = {key: row for key, row in merged.items() if key not in old_year}
    return {
        "status": "PREVIEW_ONLY", "prior_scope": "LEGACY_BASE_NOT_ORIGINAL_CERTIFIED",
        "recent_scope": "RECEIVED_MONTH_FILENAME_EVIDENCE_NOT_OFFICIAL_ISSUE_DATE",
        "annual_completeness_proved": False, "atomic_snapshot_proved": False,
        "official_issue_date_proved": False, "business_acceptance_certified": False,
        "source_writes": 0, "target_writes": 0, "prior": totals(prior),
        "recent": totals(recent), "annual_candidate": totals(merged),
        "monthly_candidate": monthly(merged), "old_service_2026": totals(old_year),
        "old_service_other_years": totals(old_other), "missing_service_candidates": totals(missing),
        "cross_period_duplicate_ids": 0, "canonical_net_parity": True,
    }


def main():
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    from urllib.parse import quote
    from unified_followup_sync import SRC, DST
    creds = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    session = AuthorizedSession(creds)
    def read_all():
        snapshots = []
        for side, tab, span in READS:
            book = SRC if side == "source" else DST
            address = quote("'" + tab + "'!" + span, safe="")
            response = session.get(
                "https://sheets.googleapis.com/v4/spreadsheets/" + book + "/values/" + address,
                params={"valueRenderOption": "UNFORMATTED_VALUE"}, timeout=45,
            )
            response.raise_for_status()
            rows = response.json().get("values")
            if not isinstance(rows, list) or not rows:
                raise ValueError("SOURCE_RANGE_EMPTY_OR_UNVERIFIED")
            snapshots.append(rows)
        return snapshots
    first = read_all()
    report = preview(*first)
    if first != read_all():
        raise ValueError("SOURCE_SNAPSHOT_CHANGED")
    report["source_reread_equal"] = True
    print("ANNUAL_REVENUE_DASHBOARD_PREVIEW " + json.dumps(report, sort_keys=True), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never disclose private identifiers or external response bodies.
        print("ANNUAL_REVENUE_DASHBOARD_HOLD " + type(exc).__name__, flush=True)
        raise SystemExit(2) from None
