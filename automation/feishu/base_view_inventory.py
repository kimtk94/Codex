#!/usr/bin/env python3
"""Read-only metadata inventory of the Feishu sales Bases and source spreadsheet.

Lists tables, views (id, name, type), field names, record totals and
dashboards. Never reads or prints record contents. Only GET requests are made
after authentication. Names are written to a short-lived JSON artifact; the
job log shows counts only.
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
            "views": [{"view_id": v.get("view_id"), "name": v.get("view_name"),
                       "type": v.get("view_type")} for v in views],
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
    path = pathlib.Path(os.environ.get("INVENTORY_PATH", "audit-results/feishu-view-inventory.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
