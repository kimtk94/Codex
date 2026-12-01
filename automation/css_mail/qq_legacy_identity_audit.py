#!/usr/bin/env python3
"""Bounded, read-only QQ original Message-ID proof for common UID anomalies."""
import imaplib
import json
import os
import re
from collections import Counter, defaultdict
from email import policy
from email.parser import BytesParser

LIMIT = 200
BOOK = "1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY"
RANGES = ["'All Emails'!A:B", "'CSS Git Ingest'!A:E"]
HEADERS = [["uid", "message_id"], ["ingest_key", "message_id", "imap_uid", "folder", "uidvalidity"]]


def token(value):
    return str(value).strip() if value is not None else ""


def uint(value):
    return bool(re.fullmatch(r"[1-9][0-9]{0,9}", value)) and int(value) <= 4294967295


def read_snapshot(session):
    response = session.get(
        "https://sheets.googleapis.com/v4/spreadsheets/" + BOOK + "/values:batchGet",
        params=[("ranges", r) for r in RANGES] + [("valueRenderOption", "UNFORMATTED_VALUE")],
        timeout=90)
    response.raise_for_status()
    blocks = response.json().get("valueRanges", [])
    if len(blocks) != 2:
        raise ValueError("SNAPSHOT_SCOPE")
    grids = [block.get("values", []) for block in blocks]
    for grid, header in zip(grids, HEADERS):
        if not grid or grid[0] != header:
            raise ValueError("SCHEMA")
    return grids


def targets(grids, folders):
    old, stage = defaultdict(set), defaultdict(set)
    seen = set()
    for row in grids[0][1:]:
        if not row or not token(row[0]):
            if any(token(v) for v in row):
                raise ValueError("LEGACY_KEY_MISSING")
            continue
        m = re.fullmatch(r"(?:(INBOX|SENT):)?([1-9][0-9]{0,9})", token(row[0]), re.I)
        if not m or not uint(m[2]):
            raise ValueError("LEGACY_UID")
        old[((m[1] or "INBOX").upper(), m[2])].add(token(row[1]) if len(row)>1 else "")
    for row in grids[1][1:]:
        if not row or not token(row[0]):
            if any(token(v) for v in row):
                raise ValueError("STAGING_KEY_MISSING")
            continue
        if len(row) < 5:
            raise ValueError("STAGING_ROW")
        key, mid, uid, folder, epoch = map(token, row[:5])
        if key in seen or not uint(uid) or not uint(epoch) or key != "|".join((folder, epoch, uid)):
            raise ValueError("STAGING_KEY")
        seen.add(key)
        role = next((r for r, f in folders.items() if f == folder), None)
        if role:
            stage[(role, uid)].add((epoch, mid))
    result = {}
    for k in old.keys() & stage.keys():
        a, b = old[k], stage[k]
        mids = {mid for epoch, mid in b}
        if len(a) == len(mids) == len(b) == 1 and a == mids and "" not in a:
            continue
        result[k] = (a, b)
    return result


def payload_for_uid(items, uid):
    if (not isinstance(items, list) or len(items) != 2
            or not isinstance(items[0], tuple) or len(items[0]) != 2
            or not all(isinstance(v, bytes) for v in (*items[0], items[1]))):
        raise ValueError("FETCH_FRAME")
    (frame, payload), tail = items
    field = rb"BODY\[HEADER\.FIELDS \(\s*MESSAGE-ID\s*\)\]\s+\{([0-9]+)\}"
    first = re.fullmatch(rb"[0-9]+ \(\s*UID\s+([0-9]+)\s+" + field, frame, re.I)
    last = re.fullmatch(rb"[0-9]+ \(\s*" + field, frame, re.I)
    if first and re.fullmatch(rb"\s*\)\s*", tail):
        returned, size = first.groups()
    elif last:
        suffix = re.fullmatch(rb"\s*UID\s+([0-9]+)\s*\)\s*", tail, re.I)
        if not suffix:
            raise ValueError("FETCH_UID")
        returned, size = suffix[1], last[1]
    else:
        raise ValueError("FETCH_FRAME")
    if returned != uid.encode("ascii") or int(size) != len(payload) or len(payload) > 65536:
        raise ValueError("FETCH_LITERAL")
    return payload


def message_id(payload):
    if payload == b"\r\n":
        raise ValueError("MESSAGE_ID_ABSENT")
    if not payload.endswith(b"\r\n\r\n"):
        raise ValueError("HEADER_INCOMPLETE")
    msg = BytesParser(policy=policy.default).parsebytes(payload, headersonly=True)
    fields = list(msg.raw_items())
    if msg.defects or any(name.lower() != "message-id" for name, _ in fields):
        raise ValueError("HEADER_PARSE_UNVERIFIED")
    if len(fields) > 1:
        raise ValueError("MESSAGE_ID_MULTIPLE")
    if len(fields) != 1:
        raise ValueError("HEADER_PARSE_UNVERIFIED")
    value = fields[0][1].strip()
    if not value:
        raise ValueError("MESSAGE_ID_EMPTY")
    if not re.fullmatch(r"<[!-~]+@[!-~]+>", value) or any(c in value[1:-1] for c in "<>"):
        raise ValueError("MESSAGE_ID_MALFORMED")
    return value


def classify(source, legacy, staging):
    if len(legacy) != 1 or len(staging) != 1:
        return "AMBIGUOUS_STORED_ID"
    a, b = next(iter(legacy)), next(iter(staging))
    if not a or not b:
        if a == source or b == source:
            return "ONE_BLANK_OTHER_MATCHES"
        return "BLANK_OR_OTHER_MISMATCH"
    if a == source and b == source:
        return "BOTH_MATCH"
    if a == source:
        return "LEGACY_MATCH_ONLY"
    if b == source:
        return "STAGING_MATCH_ONLY"
    return "NEITHER_MATCH"


def selected_epoch(im, folder, resolver):
    if not folder or any(c in folder for c in ('"', "\\", "\r", "\n", "\x00")):
        raise ValueError("MAILBOX_NAME")
    status, _ = im.select('"' + folder + '"', readonly=True)
    if status != "OK":
        raise ValueError("SELECT_FAILED")
    epoch = resolver(im, folder)
    if not uint(epoch):
        raise ValueError("EPOCH")
    return epoch



def repair_preview(grids, folders, proofs):
    """Pure in-memory B-column projection; never emits coordinates or IDs."""
    legacy, stage, ids = defaultdict(list), defaultdict(list), defaultdict(list)
    for n, row in enumerate(grids[0][1:], 2):
        if not row or not token(row[0]):
            continue
        m = re.fullmatch(r"(?:(INBOX|SENT):)?([1-9][0-9]{0,9})", token(row[0]), re.I)
        if not m or not uint(m[2]):
            raise ValueError("LEGACY_UID")
        legacy[((m[1] or "INBOX").upper(), m[2])].append(row)
    for n, row in enumerate(grids[1][1:], 2):
        if not row or not token(row[0]):
            continue
        key, mid, uid, folder, epoch = map(token, row[:5])
        stage[key].append((n, row))
        if mid:
            ids[mid.casefold()].append(n)
    holds = Counter()
    edits = {}
    wanted = Counter(source.casefold() for key, old, source in proofs)
    for key, old, source in proofs:
        folder, epoch, uid = key.split("|")
        role = next((r for r, f in folders.items() if f == folder), None)
        a, b = legacy[(role, uid)], stage[key]
        if len(a) != 1 or len(b) != 1:
            holds["NONUNIQUE_SOURCE_ROW"] += 1
            continue
        n, row = b[0]
        if (len(a[0]) < 2 or a[0][1] != source or row[0] != key
                or row[1] != old or not old or old == source):
            holds["RAW_VALUE_MISMATCH"] += 1
            continue
        if (wanted[source.casefold()] != 1 or ids[source.casefold()]
                or ids[old.casefold()] != [n] or n in edits):
            holds["MESSAGE_ID_COLLISION"] += 1
            continue
        edits[n] = source
    projected = [list(row) for row in grids[1]]
    for n, value in edits.items():
        projected[n-1][1] = value
    changed = {(n, c) for n, (a, b) in enumerate(zip(grids[1], projected), 1)
               for c, (x, y) in enumerate(zip(a, b), 1) if x != y}
    if changed != {(n, 2) for n in edits} or len(edits) + sum(holds.values()) != len(proofs):
        raise ValueError("PREVIEW_SCOPE")
    return {"candidate_count": len(proofs), "eligible_cells": len(edits),
            "held": dict(holds), "projected_changed_columns": ["B"] if edits else [],
            "projected_other_cells_changed": 0, "projection_scope": "STAGING_A:E_ONLY",
            "production_writes": 0, "approval_required": True,
            "apply_implemented": False, "row_coordinates_logged": False}


def verify_folder(im, folder, candidates, resolver, proofs=None):
    before = selected_epoch(im, folder, resolver)
    counts = Counter()
    for uid, (legacy, stage) in sorted(candidates.items(), key=lambda x: int(x[0])):
        if {epoch for epoch, mid in stage} != {before}:
            counts["STAGING_EPOCH_HOLD"] += 1
            continue
        try:
            status, items = im.uid("FETCH", uid, "(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
            if status != "OK":
                raise ValueError("FETCH_FAILED")
            original = message_id(payload_for_uid(items, uid))
            label = classify(original, legacy, {mid for epoch, mid in stage})
            counts[label] += 1
            if proofs is not None and label == "LEGACY_MATCH_ONLY":
                proofs.append(("|".join((folder, before, uid)), next(iter(stage))[1], original))
        except ValueError as exc:
            allowed = {"FETCH_FAILED", "FETCH_FRAME", "FETCH_UID", "FETCH_LITERAL",
                       "HEADER_INCOMPLETE", "HEADER_PARSE_UNVERIFIED", "MESSAGE_ID_ABSENT",
                       "MESSAGE_ID_EMPTY", "MESSAGE_ID_MULTIPLE", "MESSAGE_ID_MALFORMED"}
            reason = str(exc) if str(exc) in allowed else "PARSE_UNVERIFIED"
            counts["ORIGINAL_HEADER_HOLD_" + reason] += 1
        except (TypeError, UnicodeError, imaplib.IMAP4.error, OSError):
            counts["ORIGINAL_HEADER_HOLD_TRANSPORT_OR_TYPE"] += 1
    if selected_epoch(im, folder, resolver) != before:
        raise ValueError("MAILBOX_EPOCH_CHANGED")
    return counts


def run():
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    from incremental_sync import folder_names
    from qq_historical_invoice_backfill_2026_safe import resolve_uidvalidity

    cred = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    with AuthorizedSession(cred) as session:
        before = read_snapshot(session)
        with imaplib.IMAP4_SSL("imap.exmail.qq.com", 993, timeout=30) as im:
            im.login(os.environ["CSS_QQ_MAIL_ADDRESS"], os.environ["CSS_QQ_MAIL_AUTH_CODE"])
            selectable = [(f, t) for f, t in folder_names(im)
                          if not re.search(r"\\noselect\b", t.split(")", 1)[0])]
            inbox = [f for f, _ in selectable if f.upper() == "INBOX"]
            sent = [f for f, t in selectable if re.search(r"\\sent\b", t.split(")", 1)[0])
                    or f.lower() in ("sent", "sent messages", "sent items")]
            if len(inbox) != 1 or len(sent) != 1 or inbox[0] == sent[0]:
                raise ValueError("MAILBOX_SCOPE")
            folders = {"INBOX": inbox[0], "SENT": sent[0]}
            candidates = targets(before, folders)
            if len(candidates) > LIMIT:
                print("QQ_LEGACY_IDENTITY " + json.dumps({
                    "status": "OVER_LIMIT_HOLD", "target_count": len(candidates),
                    "source_writes": 0, "sheet_writes": 0, "historical_coverage_proved": False}))
                return 2
            result = {}
            proofs = []
            for role, folder in folders.items():
                subset = {uid: v for (r, uid), v in candidates.items() if r == role}
                result[role] = dict(verify_folder(im, folder, subset, resolve_uidvalidity, proofs))
        if before != read_snapshot(session):
            raise ValueError("SHEETS_SNAPSHOT_CHANGED")
        if len(proofs) != sum(r.get("LEGACY_MATCH_ONLY", 0) for r in result.values()):
            raise ValueError("PROOF_COUNT")
        preview = repair_preview(before, folders, proofs)
    print("QQ_LEGACY_IDENTITY " + json.dumps({
        "status": "DIAGNOSTIC_ONLY", "target_count": len(candidates),
        "folders": result, "repair_preview": preview, "source_writes": 0, "sheet_writes": 0,
        "historical_coverage_proved": False, "atomic_snapshot_proved": False}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception:
        # Do not disclose raw identifiers, transport exceptions or headers.
        print("QQ_LEGACY_IDENTITY status=SOURCE_OR_SCHEMA_HOLD")
        raise SystemExit(2) from None
