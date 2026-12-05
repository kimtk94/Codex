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
RANGES = ["'All Emails'!A:B", "'CSS Git Ingest'!A:E", "'Canonical Mail Ledger'!A:H"]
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
    if len(blocks) != 3:
        raise ValueError("SNAPSHOT_SCOPE")
    grids = [block.get("values", []) for block in blocks]
    for grid, header in zip(grids, HEADERS + [CANON_HEADER]):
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



def repair_preview(grids, folders, proofs, edits_out=None):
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
    if edits_out is not None:
        edits_out.update(edits)
    return {"candidate_count": len(proofs), "eligible_cells": len(edits),
            "held": dict(holds), "projected_changed_columns": ["B"] if edits else [],
            "projected_other_cells_changed": 0, "projection_scope": "STAGING_A:E_ONLY",
            "production_writes": 0, "approval_required": True,
            "apply_implemented": False, "row_coordinates_logged": False}



CANON_HEADER = ["canonical_key", "source_table", "source_row", "legacy_uid",
                "imap_folder", "imap_uid", "uidvalidity", "message_id"]
CACHE_HEADER = ["Mail UID", "Message-ID", "Thread Key"]
CACHE_BOOK = "1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI"


def cache_snapshot(session):
    response = session.get(
        "https://sheets.googleapis.com/v4/spreadsheets/" + CACHE_BOOK + "/values:batchGet",
        params=[("ranges", "'CSS Mail Inbox Raw'!A:C"),
                ("valueRenderOption", "UNFORMATTED_VALUE")], timeout=90)
    response.raise_for_status()
    blocks = response.json().get("valueRanges", [])
    if len(blocks) != 1:
        raise ValueError("CACHE_SCOPE")
    grid = blocks[0].get("values", [])
    if not grid or grid[0] != CACHE_HEADER:
        raise ValueError("CACHE_SCHEMA")
    return grid


def integrated_preview(grids, cache, folders, proofs):
    """Validate both shadow and source identities; all-or-none projection only."""
    stage_edits = {}
    base = repair_preview(grids, folders, proofs, stage_edits)
    legacy, stage, canonical, id_index = {}, {}, {}, defaultdict(set)
    expected = {}
    for n, row in enumerate(grids[0][1:], 2):
        if not row or not token(row[0]):
            continue
        k = "legacy:All Emails:" + str(n)
        expected[k] = ("All Emails", str(n))
        legacy[n] = row
    for n, row in enumerate(grids[1][1:], 2):
        if not row or not token(row[0]):
            continue
        k = "imap:" + token(row[0])
        if k in expected:
            raise ValueError("SOURCE_DUPLICATE")
        expected[k] = ("CSS Git Ingest", str(n))
        stage[n] = row
    for n, row in enumerate(grids[2][1:], 2):
        if not row or not token(row[0]):
            if any(token(v) for v in row):
                raise ValueError("CANONICAL_KEY_MISSING")
            continue
        if len(row) < 3:
            raise ValueError("CANONICAL_ROW")
        key = token(row[0])
        if key in canonical or expected.get(key) != (token(row[1]), token(row[2])):
            raise ValueError("CANONICAL_KEY_OR_LINEAGE")
        canonical[key] = (n, row)
        if len(row) > 7 and token(row[7]):
            id_index[token(row[7]).casefold()].add(key)
    if canonical.keys() != expected.keys():
        raise ValueError("CANONICAL_KEY_PARITY")
    cache_uid, cache_id, cache_key = set(), set(), set()
    for row in cache[1:]:
        if not row or not token(row[0]):
            if any(token(v) for v in row):
                raise ValueError("CACHE_KEY_MISSING")
            continue
        cache_uid.add(token(row[0]).casefold())
        if len(row)>1 and token(row[1]):
            cache_id.add(token(row[1]).casefold())
        if len(row)>2 and token(row[2]):
            cache_key.add(token(row[2]))
    legacy_by_uid = defaultdict(list)
    for n, row in legacy.items():
        m = re.fullmatch(r"(?:(INBOX|SENT):)?([1-9][0-9]{0,9})", token(row[0]), re.I)
        if not m or not uint(m[2]):
            raise ValueError("LEGACY_UID")
        legacy_by_uid[((m[1] or "INBOX").upper(), m[2])].append(n)
    holds = Counter(base["held"])
    canon_edits = {}
    for n, source in stage_edits.items():
        row = stage[n]
        key, old, uid, folder, epoch = map(token, row[:5])
        role = next((r for r, f in folders.items() if f == folder), None)
        a = legacy_by_uid[(role, uid)]
        if len(a) != 1:
            holds["LEGACY_LINEAGE"] += 1
            continue
        legacy_key = "legacy:All Emails:" + str(a[0])
        stage_key = "imap:" + key
        _, lr = canonical[legacy_key]
        cn, cr = canonical[stage_key]
        if (len(lr)<8 or len(cr)<8 or token(lr[3])!=token(legacy[a[0]][0])
                or lr[7]!=source or list(map(token, cr[4:7]))!=[folder,uid,epoch]
                or cr[7]!=old):
            holds["CANONICAL_IDENTITY_MISMATCH"] += 1
            continue
        if id_index[source.casefold()] != {legacy_key} or id_index[old.casefold()] != {stage_key}:
            holds["CANONICAL_ID_COLLISION"] += 1
            continue
        if (role is None or role.lower()+":"+uid in cache_uid or key in cache_key
                or source.casefold() in cache_id or old.casefold() in cache_id):
            holds["CACHE_COLLISION_OR_PRESENT"] += 1
            continue
        canon_edits[cn] = source
    if len(canon_edits)+sum(holds.values()) != len(proofs):
        raise ValueError("INTEGRATED_COUNT")
    eligible = len(canon_edits)
    # Do not describe a partial subset as an executable plan.
    if holds:
        stage_edits.clear()
        canon_edits.clear()
    for grid, edits, col in ((grids[1], stage_edits, 2), (grids[2], canon_edits, 8)):
        projected = [list(r) for r in grid]
        for n, value in edits.items():
            projected[n-1][col-1] = value
        changed = {(n,c) for n,(a,b) in enumerate(zip(grid, projected),1)
                   for c,(x,y) in enumerate(zip(a,b),1) if x!=y}
        if changed != {(n,col) for n in edits}:
            raise ValueError("INTEGRATED_SCOPE")
    return {"status": "HOLD" if holds else "PREVIEW_ONLY",
            "candidate_messages": len(proofs), "eligible_messages": eligible,
            "held": dict(holds), "projected_staging_b_cells": len(stage_edits),
            "projected_canonical_h_cells": len(canon_edits),
            "projected_other_cells_changed": 0,
            "canonical_source_key_parity": True,
            "projection_scope": "STAGING_A:E_CANONICAL_A:H_CACHE_A:C_ONLY",
            "production_writes": 0, "approval_required": True, "apply_implemented": False}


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
        cache_before = cache_snapshot(session)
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
        if before != read_snapshot(session) or cache_before != cache_snapshot(session):
            raise ValueError("SHEETS_SNAPSHOT_CHANGED")
        if len(proofs) != sum(r.get("LEGACY_MATCH_ONLY", 0) for r in result.values()):
            raise ValueError("PROOF_COUNT")
        preview = integrated_preview(before, cache_before, folders, proofs)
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
