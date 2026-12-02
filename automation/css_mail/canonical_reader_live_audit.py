#!/usr/bin/env python3
"""Authenticated read-only adapter parity check. Aggregate counters only."""
import json
import os
import re
import sys
import time
from collections import Counter
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession
import incremental_sync as src
from canonical_mail_reader import read_canonical_rows, adapt_rows, HEAD, TAB
from canonical_thread_preview import preview
from mail_keyed_read import read_keyed_rows
from mail_migration_inventory import fetch, InventoryReadError

def classify_difference(source, target):
    """Exclusive diagnostics; never equate differences for the strict gate."""
    if source == target:
        return "EXACT"
    if source.strip() == target:
        return "SOURCE_STRIP_ONLY"
    if source.strip() == target.strip():
        return "EDGE_WHITESPACE_OTHER"
    def line_endings(value):
        return value.replace("\r\n", "\n").replace("\r", "\n")
    if line_endings(source).strip() == line_endings(target).strip():
        return "LINE_ENDINGS_ONLY"
    def unfold(value):
        return re.sub(r"\n[ \t]+", " ", line_endings(value)).strip()
    if unfold(source) == unfold(target):
        return "HEADER_UNFOLD_ONLY"
    if source.strip().casefold() == target.strip().casefold():
        return "CASE_ONLY"
    if not target.strip() and source.strip():
        return "TARGET_VALUE_MISSING"
    if not source.strip() and target.strip():
        return "TARGET_VALUE_ADDED"
    return "CONTENT_DIFFERENCE"


def difference_counts(before, canonical, columns):
    fields = Counter()
    categories = {}
    affected = set()
    non_strip = set()
    for key in before.keys() & canonical.keys():
        for i, (a, b) in enumerate(zip(before[key], canonical[key])):
            kind = classify_difference(a, b)
            if kind == "EXACT":
                continue
            field = columns[i]
            fields[field] += 1
            categories.setdefault(field, Counter())[kind] += 1
            affected.add(key)
            if kind != "SOURCE_STRIP_ONLY":
                non_strip.add(key)
    return fields, categories, len(affected), len(non_strip)


def thread_monitor(categories, missing_keys, extra_keys):
    """Any non-strip thread drift is HOLD; no historical baseline waiver."""
    names = ("in_reply_to", "references")
    counts = Counter()
    for name in names:
        for kind, count in categories.get(name, {}).items():
            if kind != "SOURCE_STRIP_ONLY":
                counts[kind] += count
    total = sum(counts.values())
    return {"status": "HOLD" if total or missing_keys or extra_keys else "PASS",
            "thread_non_strip_cells": total,
            "thread_missing_cells": counts["TARGET_VALUE_MISSING"],
            "thread_other_difference_cells": total-counts["TARGET_VALUE_MISSING"],
            "missing_keys": missing_keys, "extra_keys": extra_keys,
            "source_writes": 0, "target_writes": 0, "apply_allowed": False}


def audit():
    credentials = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["CKD_DRIVE_SA_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    session = AuthorizedSession(credentials)
    def stage_read():
        return read_keyed_rows(lambda tab, area: fetch(session, tab, area),
                               "CSS Git Ingest", "R")
    def rows_by_key(rows):
        if not rows or rows[0] != src.COLS:
            raise RuntimeError("STAGING_HEADER_MISMATCH")
        result = {}
        for row in rows[1:]:
            if not row or not row[0]:
                continue
            key = str(row[0])
            if key in result:
                raise RuntimeError("DUPLICATE_STAGING_KEY")
            result[key] = tuple(str(row[i]) if i < len(row) and row[i] is not None
                                else "" for i in range(len(src.COLS)))
        return result
    started = time.monotonic()
    source_rows = stage_read()
    before = rows_by_key(source_rows)
    adapter_started = time.monotonic()
    # All audit-only GETs share the inventory reader's bounded pacing and
    # quota cooldown. The production adapter default remains unchanged.
    target_rows = read_canonical_rows(session,fetcher=lambda tab,area:fetch(session,tab,area))
    canonical = rows_by_key(adapt_rows(target_rows))
    adapter_seconds = round(time.monotonic() - adapter_started, 3)
    formula_rows = fetch(session,TAB,"W2:X"+str(len(target_rows)),value_render_option="FORMULA")
    # Re-read keys after formula observation to guard physical row positions.
    final_keys = fetch(session,TAB,"A:A")
    def keys(rows):
        return [str(r[0]) if r and r[0] is not None else "" for r in rows]
    if keys(target_rows) != keys(final_keys):
        raise RuntimeError("PREVIEW_TARGET_KEY_DRIFT")
    after = rows_by_key(stage_read())
    if before != after:
        raise RuntimeError("STAGING_CONTENT_DRIFT")
    # The existing adapter intentionally returns an empty batch_numbers
    # field (index 13). Report populated source values separately; do not
    # claim complete field parity or silently waive the difference.
    fields, categories, affected, non_strip = difference_counts(
        before, canonical, src.COLS)
    repair, simulated = preview(source_rows, target_rows, src.COLS, HEAD, formula_rows)
    simulated_fields, simulated_categories, _, simulated_non_strip = difference_counts(
        before, rows_by_key(adapt_rows(simulated)), src.COLS)
    repair["simulated_remaining_fields"] = dict(sorted(simulated_fields.items()))
    repair["simulated_remaining_non_strip_rows"] = simulated_non_strip
    repair["simulated_remaining_missing_values"] = sum(
        counts.get("TARGET_VALUE_MISSING", 0) for counts in simulated_categories.values())
    repair["status"] = ("PREVIEW_READY" if not repair["blocked_cells"] and
                        not simulated_non_strip else "HOLD")
    print("CANONICAL_THREAD_REPAIR_PREVIEW " + json.dumps(repair, sort_keys=True))
    summary = {
        "source_rows": len(before), "adapter_rows": len(canonical),
        "missing_keys": len(before.keys() - canonical.keys()),
        "extra_keys": len(canonical.keys() - before.keys()),
        "mismatched_fields": dict(sorted(fields.items())),
        "difference_categories": {k: dict(sorted(v.items()))
                                  for k, v in sorted(categories.items())},
        "affected_rows": affected,
        "rows_with_non_strip_difference": non_strip,
        "source_populated_batch_numbers": sum(bool(row[13]) for row in before.values()),
        "adapter_seconds": adapter_seconds,
        "total_seconds": round(time.monotonic() - started, 3),
        "source_writes": 0, "cutover_allowed": False,
    }
    summary["status"] = ("PASS" if not summary["missing_keys"] and not
                         summary["extra_keys"] and not fields else "HOLD")
    print("CANONICAL_THREAD_MONITOR " + json.dumps(
        thread_monitor(categories, summary["missing_keys"], summary["extra_keys"]),
        sort_keys=True))
    print("CANONICAL_READER_LIVE_AUDIT " + json.dumps(summary, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 2

if __name__ == "__main__":
    try:
        sys.exit(audit())
    except Exception as exc:
        # Never include remote response bodies, mail fields, or credentials.
        reason=str(exc) if isinstance(exc,InventoryReadError) else type(exc).__name__
        # Key drift is safe and useful to distinguish from a quota failure.
        if type(exc) is RuntimeError and str(exc) in (
                "MAIL_PAGE_KEY_DRIFT","MAIL_KEY_SNAPSHOT_DRIFT","STAGING_CONTENT_DRIFT",
                "PREVIEW_TARGET_KEY_DRIFT","MAIL_PAGE_SHAPE"):
            reason=str(exc)
        print("CANONICAL_READER_LIVE_AUDIT_ERROR " + reason, file=sys.stderr)
        sys.exit(1)
