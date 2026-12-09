#!/usr/bin/env python3
"""Retire dashboard widgets that graph dashboards now own. Exact allowlist only.

plan (default): read-only; prints each widget name/type/id on the two dashboards.
apply: deletes only widgets whose name AND type match the allowlist below, on the
reviewed dashboards only. Never deletes Base tables, views, records or fields.
"""
import json
import os
import subprocess
import sys

BASE = "IpMkbUD0vaFqtYs93a3csXtdn1b"
PROJECT_DASHBOARD = "blkzYT2OAVQssL3Y"   # Novogene 프로젝트 운영 대시보드
OVERVIEW_DASHBOARD = "blkagqTkkxI8dd8c"  # Novogene 통합 운영 대시보드
PROJECT_TITLE = "Novogene 프로젝트 운영 대시보드"
OVERVIEW_TITLE = "Novogene 통합 운영 대시보드"

# (dashboard, widget name, widget type) that graph dashboards own now.
RETIRE = [
    (PROJECT_DASHBOARD, "KOREA · Weekly Quote · 완료 4주 + 이번 주 (Count + 계산 K USD)", "combo"),
    (PROJECT_DASHBOARD, "Quote 계산 기준", "text"),
    (PROJECT_DASHBOARD, "월별 Revenue · VAT 제외 · M KRW (K USD)", "line"),
    (PROJECT_DASHBOARD, "월별 Revenue 표시 기준", "text"),
]
# Whole Overview page is retired; its widgets are listed so the plan shows them.


def cli(*args):
    p = subprocess.run(["lark-cli", "base", *args, "--as", "bot", "--format", "json"],
                       text=True, capture_output=True, timeout=70)
    if p.returncode:
        raise RuntimeError("RETIRE_CLI_FAILED_" + args[0])
    out = p.stdout.strip()
    return json.loads(out[out.find("{"):]) if out else {}


def items(resp):
    found = []
    def walk(node):
        if isinstance(node, dict):
            if "block_id" in node or "id" in node:
                found.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(resp)
    return found


def widgets(dashboard):
    rows = items(cli("+dashboard-block-list", "--base-token", BASE, "--dashboard-id", dashboard))
    out = {}
    for r in rows:
        ident = r.get("block_id") or r.get("id")
        if isinstance(ident, str) and ident.startswith(("cht", "blk")) and r.get("name"):
            out.setdefault(ident, (r.get("name"), r.get("type")))
    return out


def main():
    if os.environ.get("FEISHU_BASE_APP_TOKEN") != BASE:
        raise RuntimeError("RETIRE_REFUSE_OTHER_BASE")
    mode = os.environ.get("FEISHU_RETIRE_MODE", "plan")
    if mode not in {"plan", "apply"}:
        raise RuntimeError("RETIRE_BAD_MODE")
    for dash, title in ((PROJECT_DASHBOARD, PROJECT_TITLE), (OVERVIEW_DASHBOARD, OVERVIEW_TITLE)):
        for ident, (name, typ) in sorted(widgets(dash).items(), key=lambda x: str(x[1])):
            print("WIDGET dashboard=" + title + " name=" + str(name) + " type=" + str(typ) +
                  " id=" + ident)
    targets = []
    for dash, name, typ in RETIRE:
        for ident, (wname, wtype) in widgets(dash).items():
            if wname == name and wtype == typ:
                targets.append((dash, ident, name))
    print("RETIRE_MATCHED=" + str(len(targets)) + " of " + str(len(RETIRE)) + " allowlisted")
    if mode == "plan":
        print("RETIRE_PLAN_PASS writes=0")
        return
    for dash, ident, name in targets:
        cli("+dashboard-block-delete", "--base-token", BASE, "--dashboard-id", dash,
            "--block-id", ident, "--yes")
        print("RETIRED_WIDGET name=" + name)
    left = [n for n, _ in widgets(PROJECT_DASHBOARD).values()]
    still = [n for _, _, n in RETIRE if n in left]
    if still:
        raise RuntimeError("RETIRE_READBACK_STILL_PRESENT_" + str(len(still)))
    print("RETIRE_APPLY_PASS removed=" + str(len(targets)) + " customer_rows_written=0")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
        print("RETIRE_FAILED=" + reason, file=sys.stderr)
        sys.exit(1)
