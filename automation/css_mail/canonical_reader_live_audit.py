#!/usr/bin/env python3
"""Authenticated read-only adapter parity check. Aggregate counters only."""
import json
import os
import sys
import time
from collections import Counter
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession
import incremental_sync as src
from canonical_mail_reader import read_staging_compatible
from mail_keyed_read import read_keyed_rows
from mail_migration_inventory import fetch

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
    before = rows_by_key(stage_read())
    adapter_started = time.monotonic()
    canonical = rows_by_key(read_staging_compatible(session))
    adapter_seconds = round(time.monotonic() - adapter_started, 3)
    after = rows_by_key(stage_read())
    if before != after:
        raise RuntimeError("STAGING_CONTENT_DRIFT")
    shared = before.keys() & canonical.keys()
    # The existing adapter intentionally returns an empty batch_numbers
    # field (index 13). Report populated source values separately; do not
    # claim complete field parity or silently waive the difference.
    fields = Counter()
    for key in shared:
        for i, (a, b) in enumerate(zip(before[key], canonical[key])):
            if a != b:
                fields[src.COLS[i]] += 1
    summary = {
        "source_rows": len(before), "adapter_rows": len(canonical),
        "missing_keys": len(before.keys() - canonical.keys()),
        "extra_keys": len(canonical.keys() - before.keys()),
        "mismatched_fields": dict(sorted(fields.items())),
        "source_populated_batch_numbers": sum(bool(row[13]) for row in before.values()),
        "adapter_seconds": adapter_seconds,
        "total_seconds": round(time.monotonic() - started, 3),
        "source_writes": 0, "cutover_allowed": False,
    }
    summary["status"] = ("PASS" if not summary["missing_keys"] and not
                         summary["extra_keys"] and not fields else "HOLD")
    print("CANONICAL_READER_LIVE_AUDIT " + json.dumps(summary, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 2

if __name__ == "__main__":
    try:
        sys.exit(audit())
    except Exception as exc:
        # Never include remote response bodies, mail fields, or credentials.
        print("CANONICAL_READER_LIVE_AUDIT_ERROR " + type(exc).__name__, file=sys.stderr)
        sys.exit(1)
