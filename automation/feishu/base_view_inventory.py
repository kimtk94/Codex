#!/usr/bin/env python3
"""Read-only metadata inventory of the Feishu sales Bases and source spreadsheet.

Lists tables, views (id, name, type, filter/sort/group/hidden-field counts),
field names, record totals and dashboards. Never reads record contents. Only
GET requests are made to Feishu after authentication. Results are written to
a private Google Sheet (INVENTORY_SHEET_ID); the job log shows counts only.
"""
import json
import os
import pathlib
import sys
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from base_readonly_probe import request, require  # noqa: E402
from payment_table_audit import list_pages  # noqa: E402
from sheets_tab_discovery import TOKEN as SOURCE_SHEET  # noqa: E402
from sales_metrics_sync import EXPECTED_BASE  # noqa: E402


def safe(fn, default=None):
    try:
        return fn(), None
    except Exception as exc:  # noqa: BLE001 - fixed code only
        msg = str(exc)
        return default, (msg if msg[:40].replace("_", "").isalnum() else type(exc).__name__)


def record_total(root, token):
    resp = request("GET", root + "/records?page_size=1", token=token)
    if resp.get("code") != 0:
        raise RuntimeError("API_CODE_" + str(resp.get("code")))
    data = resp.get("data") or {}
    return data.get("total")


def view_props(root, view_id, token):
    resp, err = safe(lambda: request("GET", root + "/views/" + view_id, token=token), {})
    if err or (resp or {}).get("code") != 0:
        return {"props_error": err or "API_CODE_" + str((resp or {}).get("code"))}
    prop = (((resp.get("data") or {}).get("view") or {}).get("property")) or {}
    flt = prop.get("filter_info") or {}
    return {"filters": len(flt.get("conditions") or []),
            "filter_conjunction": flt.get("conjunction") or "",
            "hidden_fields": len(prop.get("hidden_fields") or []),
            "sorts": len(prop.get("sort_info") or []) if isinstance(prop.get("sort_info"), list) else 0,
            "groups": len(prop.get("group_info") or []) if isinstance(prop.get("group_info"), list) else 0}


def inventory_base(app_token, token):
    prefix = "/open-apis/bitable/v1/apps/" + urllib.parse.quote(app_token, safe="")
    out = {"tables": [], "dashboards": [], "errors": {}}
    tables, err = safe(lambda: list(list_pages(prefix + "/tables", token)), [])
    if err:
        out["errors"]["tables"] = err
    for t in tables:
        root = prefix + "/tables/" + t["table_id"]
        views, verr = safe(lambda: list(list_pages(root + "/views", token)), [])
        fields, ferr = safe(lambda: list(list_pages(root + "/fields", token)), [])
        total, rerr = safe(lambda: record_total(root, token))
        out["tables"].append({
            "table_id": t.get("table_id"), "name": t.get("name"),
            "record_total": total,
            "fields": [{"name": f.get("field_name"), "type": f.get("type"),
                        "ui_type": f.get("ui_type")} for f in fields],
            "views": [dict({"view_id": v.get("view_id"), "name": v.get("view_name"),
                            "type": v.get("view_type")}, **view_props(root, v.get("view_id"), token))
                      for v in views],
            "errors": {k: e for k, e in (("views", verr), ("fields", ferr), ("records", rerr)) if e},
        })
    dashboards, derr = safe(lambda: list(list_pages(prefix + "/dashboards", token)), [])
    if derr:
        out["errors"]["dashboards"] = derr
    out["dashboards"] = [{"block_id": d.get("block_id"), "name": d.get("name")} for d in dashboards]
    return out


def inventory_sheet(token):
    resp = request("GET", "/open-apis/sheets/v3/spreadsheets/" + SOURCE_SHEET + "/sheets/query",
                   token=token)
    if resp.get("code") != 0:
        raise RuntimeError("API_CODE_" + str(resp.get("code")))
    return [{"sheet_id": s.get("sheet_id"), "title": s.get("title"), "index": s.get("index"),
             "rows": (s.get("grid_properties") or {}).get("row_count")}
            for s in (resp.get("data") or {}).get("sheets") or []]


def main():
    auth = request("POST", "/open-apis/auth/v3/tenant_access_token/internal",
                   body={"app_id": require("FEISHU_APP_ID"), "app_secret": require("FEISHU_APP_SECRET")})
    if auth.get("code") != 0 or not auth.get("tenant_access_token"):
        raise RuntimeError("AUTH_FAILED")
    token = auth["tenant_access_token"]
    bases = {"secret_base": require("FEISHU_BASE_APP_TOKEN")}
    if EXPECTED_BASE != bases["secret_base"]:
        bases["sales_workspace"] = EXPECTED_BASE
    result = {"bases": {}, "source_sheet": None}
    for label, app in bases.items():
        result["bases"][label] = {"app_token": app, **inventory_base(app, token)}
        b = result["bases"][label]
        print(f"INVENTORY base={label} tables={len(b['tables'])} "
              f"views={sum(len(t['views']) for t in b['tables'])} dashboards={len(b['dashboards'])} "
              f"errors={len(b['errors'])}")
    tabs, err = safe(lambda: inventory_sheet(token), [])
    result["source_sheet"] = {"tabs": tabs, "error": err}
    print(f"INVENTORY source_sheet tabs={len(tabs)} error={err}")
    write_sheet(result)
    return 0


def tabs_from(result):
    views = [["Base", "Table", "Table ID", "Records", "View ID", "View name", "View type",
              "Filters", "Conjunction", "Sorts", "Groups", "Hidden fields", "Error"]]
    fields = [["Base", "Table", "Field", "Type", "UI type"]]
    tables = [["Base", "Table", "Table ID", "Records", "Views", "Fields", "Error"]]
    for label, b in result["bases"].items():
        for t in b["tables"]:
            tables.append([label, t["name"], t["table_id"], t["record_total"], len(t["views"]),
                           len(t["fields"]), json.dumps(t["errors"]) if t["errors"] else ""])
            for v in t["views"]:
                views.append([label, t["name"], t["table_id"], t["record_total"], v["view_id"], v["name"],
                              v["type"], v.get("filters", ""), v.get("filter_conjunction", ""),
                              v.get("sorts", ""), v.get("groups", ""), v.get("hidden_fields", ""),
                              v.get("props_error", "")])
            for f in t["fields"]:
                fields.append([label, t["name"], f["name"], f["type"], f["ui_type"]])
        for d in b["dashboards"]:
            tables.append([label, "[dashboard] " + str(d["name"]), d["block_id"], "", "", "", ""])
    src = [["Sheet ID", "Title", "Index", "Rows"]] + [
        [x["sheet_id"], x["title"], x["index"], x["rows"]] for x in result["source_sheet"]["tabs"]]
    out = {"Tables": tables, "Views": views}
    # Also split views into 45-row pages so each page is readable on its own.
    for i in range(1, len(views), 45):
        out["Views p" + str(i // 45 + 1)] = [views[0]] + views[i:i + 45]
    out.update({"Fields": fields, "Source Sheet Tabs": src})
    return out


def write_sheet(result):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    sheet = require("INVENTORY_SHEET_ID")
    creds = service_account.Credentials.from_service_account_info(
        json.loads(require("GCP_SERVICE_ACCOUNT_JSON")),
        scopes=["https://www.googleapis.com/auth/spreadsheets"])
    s = AuthorizedSession(creds)
    base = "https://sheets.googleapis.com/v4/spreadsheets/" + sheet
    meta = s.get(base, params={"fields": "sheets.properties.title"}, timeout=30)
    if not meta.ok:
        raise RuntimeError("SHEETS_HTTP_" + str(meta.status_code))
    have = {x["properties"]["title"] for x in meta.json().get("sheets", [])}
    tabs = tabs_from(result)
    add = [{"addSheet": {"properties": {"title": t}}} for t in tabs if t not in have]
    if add:
        r = s.post(base + ":batchUpdate", json={"requests": add}, timeout=30)
        if not r.ok:
            raise RuntimeError("SHEETS_HTTP_" + str(r.status_code))
    for title, rows in tabs.items():
        rng = urllib.parse.quote("'" + title + "'", safe="")
        s.post(base + "/values/" + rng + ":clear", json={}, timeout=30)
        r = s.put(base + "/values/" + rng + "!A1", params={"valueInputOption": "RAW"},
                  json={"values": [["" if c is None else c for c in row] for row in rows]}, timeout=60)
        if not r.ok:
            raise RuntimeError("SHEETS_HTTP_" + str(r.status_code))
        print(f"INVENTORY_SHEET tab={title} rows={len(rows) - 1}")


if __name__ == "__main__":
    sys.exit(main())
