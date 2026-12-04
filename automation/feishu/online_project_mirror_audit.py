#!/usr/bin/env python3
"""Independent Online-Project Base-to-Google snapshot audit. No writes."""
import datetime as dt
import json
import sys
import urllib.parse
from pathlib import Path
from zoneinfo import ZoneInfo

import qq_mail_ingest as q
from latest_source_sync import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops"))
from css_authenticated_original_probes import SHEET_ID, read_range, sheets_session

TAB = "Feishu Latest Online"
MANIFEST = "'Feishu Source Manifest'!A1:G12"
MAX_ROWS = 10000
MAX_COLS = 52


def read_records(path, token):
    """Bounded, fail-closed GET pagination for independent source proof."""
    rows, seen, cursor, expected = [], set(), "", None
    for _ in range(MAX_ROWS // 100 + 1):
        query = urllib.parse.urlencode({"page_size": 100, **({"page_token": cursor} if cursor else {})})
        page = q.api("GET", path + "?" + query, token, action="online_audit_records")
        if (not isinstance(page, dict) or not isinstance(page.get("items"), list)
                or type(page.get("has_more")) is not bool):
            raise ValueError("ONLINE_SOURCE_PAGE_INVALID")
        if "total" in page:
            total = page["total"]
            if (type(total) is not int or not 0 <= total <= MAX_ROWS
                    or (expected is not None and expected != total)):
                raise ValueError("ONLINE_SOURCE_TOTAL_INVALID")
            expected = total
        items = page["items"]
        if len(items) > 100 or any(not isinstance(item, dict) for item in items):
            raise ValueError("ONLINE_SOURCE_ITEMS_INVALID")
        rows.extend(items)
        if len(rows) > MAX_ROWS or (expected is not None and len(rows) > expected):
            raise ValueError("ONLINE_SOURCE_BOUNDS")
        if not page["has_more"]:
            if expected is not None and len(rows) != expected:
                raise ValueError("ONLINE_SOURCE_TOTAL_MISMATCH")
            return rows
        cursor = page.get("page_token")
        if not items or not isinstance(cursor, str) or not cursor.strip() or cursor in seen:
            raise ValueError("ONLINE_SOURCE_CONTINUATION_INVALID")
        seen.add(cursor)
    raise ValueError("ONLINE_SOURCE_PAGE_LIMIT")


def index(grid, width):
    if not grid or len(grid) > MAX_ROWS + 1:
        raise ValueError("ONLINE_GRID_BOUNDS")
    out = {}
    for row in grid[1:]:
        if not any(text(v) for v in row):
            continue
        if any(text(v) for v in row[width:]):
            raise ValueError("ONLINE_EXTRA_CELLS")
        key = text(row[0])
        if not key or key in out:
            raise ValueError("ONLINE_RECORD_ID_INVALID")
        out[key] = [text(v) for v in row[1:width]] + [""] * max(0, width - len(row))
    return out


def compare(source, mirror, manifest, source_id, date):
    headers = source[0]
    if (not headers or headers[0] != "Feishu Record ID" or len(headers) > MAX_COLS
            or not all(isinstance(h, str) and h.strip() for h in headers)
            or len({h.strip().casefold() for h in headers}) != len(headers)):
        raise ValueError("ONLINE_HEADER_INVALID")
    if not mirror or [text(x) for x in mirror[0]] != headers:
        raise ValueError("ONLINE_MIRROR_HEADER_MISMATCH")
    s, m = index(source, len(headers)), index(mirror, len(headers))
    if not s:
        raise ValueError("ONLINE_SOURCE_EMPTY")
    rows = [r for r in manifest[1:] if r and r[0] == "Online-Project"]
    if len(rows) != 1 or len(rows[0]) < 6:
        raise ValueError("ONLINE_MANIFEST_INVALID")
    row = rows[0]
    matched = (str(row[1]) == date and str(row[3]) == source_id
               and str(row[4]) == str(len(s)) and row[5] == "BASE_FIELDS")
    common = s.keys() & m.keys()
    changed = sum(a != b for k in common for a, b in zip(s[k], m[k]))
    missing, extra = len(s.keys() - m.keys()), len(m.keys() - s.keys())
    passed = matched and not (missing or extra or changed)
    return {"state": "PASS_SNAPSHOT_PROJECTION_ONLY" if passed else "ONLINE_MIRROR_HOLD",
            "source_rows": len(s), "mirror_rows": len(m), "missing_records": missing,
            "extra_records": extra, "changed_cells": changed, "manifest_match": matched,
            "forecast_authority_verified": False, "business_writes": 0}


def main():
    session = sheets_session()
    before = read_range(session, SHEET_ID, MANIFEST)
    token, root = q.auth()
    tables = q.list_all(root + "/tables", token, "online_audit_tables")
    matches = [r for r in tables if r.get("name") == "Online-Project"]
    if len(matches) != 1 or not matches[0].get("table_id"):
        raise ValueError("ONLINE_SOURCE_TABLE_INVALID")
    tid = matches[0]["table_id"]
    path = root + "/tables/" + urllib.parse.quote(tid, safe="")
    fields = q.list_all(path + "/fields", token, "online_audit_fields")
    records = read_records(path + "/records", token)
    if len(records) > MAX_ROWS or len(fields) >= MAX_COLS:
        raise ValueError("ONLINE_SOURCE_BOUNDS")
    headers = ["Feishu Record ID"] + [f.get("field_name") for f in fields]
    if not all(isinstance(h, str) and h.strip() for h in headers):
        raise ValueError("ONLINE_SOURCE_FIELD_INVALID")
    source = [headers] + [[r.get("record_id")] +
        [text((r.get("fields") or {}).get(h)) for h in headers[1:]] for r in records]
    url = "https://sheets.googleapis.com/v4/spreadsheets/" + SHEET_ID
    response = session.get(url, params={"fields": "sheets.properties(title,gridProperties)"}, timeout=60)
    response.raise_for_status()
    props = [s["properties"] for s in response.json().get("sheets", [])
             if s.get("properties", {}).get("title") == TAB]
    if len(props) != 1:
        raise ValueError("ONLINE_MIRROR_TAB_INVALID")
    grid = props[0]["gridProperties"]
    n, w = grid["rowCount"], grid["columnCount"]
    if not 1 <= n <= MAX_ROWS + 1 or not 1 <= w <= MAX_COLS:
        raise ValueError("ONLINE_MIRROR_BOUNDS")
    last = chr(64+w) if w <= 26 else "A" + chr(64+w-26)
    mirror = read_range(session, SHEET_ID, "'" + TAB + "'!A1:" + last + str(n))
    after = read_range(session, SHEET_ID, MANIFEST)
    if before != after:
        raise ValueError("ONLINE_MANIFEST_CHANGED")
    report = compare(source, mirror, before, tid, dt.datetime.now(ZoneInfo("Asia/Seoul")).date().isoformat())
    print("ONLINE_ORIGINAL_MIRROR_AUDIT " + json.dumps(report, sort_keys=True))
    return 0 if report["state"] == "PASS_SNAPSHOT_PROJECTION_ONLY" else 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print("ONLINE_ORIGINAL_MIRROR_FAILED " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
