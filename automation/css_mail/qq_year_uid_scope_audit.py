#!/usr/bin/env python3
"""Read-only current mailbox UID denominator, not exact KST/Header-date coverage."""
import datetime as dt
import hashlib
import imaplib
import json
import os
import re

from full_mailbox_coverage_audit import select_readonly, selected_epoch
from qq_preview_diagnostic import validated_uid_search

START = "01-Jan-2026"
END = "01-Jan-2027"
PAD_START = "31-Dec-2025"
PAD_END = "02-Jan-2027"


SAFE_REASONS = frozenset({
    "DATE_PARTITION_OVERLAP", "DATE_PARTITION_INCOMPLETE", "PADDED_SCOPE_INCONSISTENT",
    "MAILBOX_EPOCH_CHANGED", "MAILBOX_COUNT_CHANGED", "MAILBOX_UID_OR_DATE_SCOPE_CHANGED",
    "MAILBOX_SCOPE_AMBIGUOUS", "STAGING_SCHEMA", "DUPLICATE_STAGING_KEY",
    "FEISHU_DIRECTION_MISMATCH", "CROSS_SINK_PARTITION", "FEISHU_KEY_SCHEMA",
    "FEISHU_PAGE_SHAPE", "FEISHU_TOTAL_CHANGED", "FEISHU_RECORD_ID",
    "FEISHU_FIELD_PROJECTION_UNSUPPORTED", "FEISHU_DUPLICATE_SMOKE",
    "FEISHU_KEY_OR_DIRECTION", "FEISHU_PAGE_COUNT", "FEISHU_PAGINATION",
    "FEISHU_PAGE_LIMIT", "FEISHU_MAIL_TABLE_MISSING", "FEISHU_SNAPSHOT_CHANGED",
    "STAGING_SNAPSHOT_CHANGED", "QQ_BACKFILL_SEARCH_UNAVAILABLE",
    "GAP_TARGET_CAP_EXCEEDED", "GAP_SOURCE_CHANGED", "GAP_FEISHU_REQUIRED",
    "UIDVALIDITY_UNAVAILABLE_AFTER_STATUS",
})
SAFE_PHASES = frozenset({
    "CONFIG", "FEISHU_AUTH_TABLE", "CSS_FIRST", "FEISHU_FIRST",
    "IMAP_CONNECT", "IMAP_LOGIN", "IMAP_ROLES", "IMAP_INBOX", "IMAP_SENT",
    "IMAP_CLOSE", "FEISHU_SECOND", "CSS_SECOND", "COMPARE_FEISHU", "COMPARE_CSS",
})


def safe_failure(phase, exc):
    """Never expose arbitrary exception messages, raw source data or credentials."""
    reason = "UNCLASSIFIED"
    if type(exc) in (ValueError, RuntimeError) and str(exc) in SAFE_REASONS:
        reason = str(exc)
    elif type(exc).__name__ == "SafeError":
        m = re.fullmatch(r"(year_scope_read_keys|audit_tables|table_list|field_list|feishu_auth)_(HTTP|CODE)_([0-9]{1,9})", str(exc))
        if m:
            reason = "FEISHU_API_" + m.group(2) + "_" + m.group(3)
        elif re.fullmatch(r"(year_scope_read_keys|table_list|field_list|feishu_auth)_NETWORK_ERROR", str(exc)):
            reason = "FEISHU_NETWORK_ERROR"
        else:
            reason = "FEISHU_SAFE_ERROR_OTHER"
    elif isinstance(exc, TimeoutError):
        reason = "TIMEOUT"
    elif isinstance(exc, imaplib.IMAP4.error):
        reason = "IMAP_PROTOCOL_ERROR"
    elif type(exc).__name__ == "HTTPError":
        status = getattr(getattr(exc, "response", None), "status_code", None)
        reason = "HTTP_" + str(status) if type(status) is int and 100 <= status <= 599 else "HTTP_ERROR"
    return {"status":"SOURCE_OR_STABILITY_HOLD",
            "phase":phase if phase in SAFE_PHASES else "UNKNOWN",
            "reason":reason, "source_writes":0, "sheet_writes":0, "cursor_writes":0}


class AuditFailure(Exception):
    def __init__(self, phase, exc):
        self.report = safe_failure(phase, exc)
        super().__init__("YEAR_SCOPE_HOLD")


def checked(phase, fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as exc:
        raise AuditFailure(phase, exc) from None


def search(im, *criteria):
    return validated_uid_search(*im.uid("SEARCH", None, *criteria))


def snapshot(im):
    all_uids = search(im, "ALL")
    before = search(im, "BEFORE", START)
    year = search(im, "SINCE", START, "BEFORE", END)
    after = search(im, "SINCE", END)
    padded = search(im, "SINCE", PAD_START, "BEFORE", PAD_END)
    if before & year or before & after or year & after:
        raise ValueError("DATE_PARTITION_OVERLAP")
    if before | year | after != all_uids:
        raise ValueError("DATE_PARTITION_INCOMPLETE")
    if not year <= padded <= all_uids:
        raise ValueError("PADDED_SCOPE_INCONSISTENT")
    return all_uids, year, padded



GAP_CAP_PER_FOLDER = 200
KST = dt.timezone(dt.timedelta(hours=9))
YEAR_START = dt.datetime(2026, 1, 1, tzinfo=KST)
YEAR_END = dt.datetime(2027, 1, 1, tzinfo=KST)


def date_bucket(value):
    if value is None or value.tzinfo is None or value.utcoffset() is None:
        return "TIMEZONE_UNVERIFIED"
    date = value.astimezone(KST)
    return "PRE_2026" if date < YEAR_START else "2026" if date < YEAR_END else "POST_2026"


def date_header_bucket(payload):
    from email.parser import BytesHeaderParser
    from email.policy import default
    from email.utils import parsedate_to_datetime
    try:
        msg = BytesHeaderParser(policy=default).parsebytes(payload)
        raw = msg.get_all("Date", [])
        if not raw:
            return "DATE_ABSENT"
        if len(raw) != 1:
            return "DATE_DUPLICATE"
        value = parsedate_to_datetime(str(raw[0]))
        return date_bucket(value)
    except (ValueError, TypeError, OverflowError, IndexError):
        return "DATE_INVALID"


def bound_gap_metadata(im, uid):
    """Bind exactly one bounded literal and INTERNALDATE to the requested UID."""
    status, items = im.uid("FETCH", uid, "(UID INTERNALDATE BODY.PEEK[HEADER.FIELDS (DATE)])")
    if status != "OK":
        return "FETCH_UNVERIFIED", "FETCH_UNVERIFIED"
    if (not isinstance(items, (tuple,list)) or len(items) != 2 or
            not isinstance(items[0], tuple) or len(items[0]) != 2 or items[1] != b")"):
        return "FRAME_UNVERIFIED", "FRAME_UNVERIFIED"
    meta, payload = items[0]
    if not isinstance(meta, bytes) or not isinstance(payload, bytes) or len(payload)>16384:
        return "FRAME_UNVERIFIED", "FRAME_UNVERIFIED"
    pattern = rb'[1-9][0-9]* \(UID ([1-9][0-9]*) INTERNALDATE "([^"\r\n]+)" BODY\[HEADER\.FIELDS \(DATE\)\] \{([0-9]+)\}'
    match = re.fullmatch(pattern, meta, re.I)
    if not match:
        # Attribute order may differ; accept only the other explicitly bound form.
        alt = re.fullmatch(rb'[1-9][0-9]* \(INTERNALDATE "([^"\r\n]+)" UID ([1-9][0-9]*) BODY\[HEADER\.FIELDS \(DATE\)\] \{([0-9]+)\}', meta, re.I)
        if not alt:
            return "FRAME_UNVERIFIED", "FRAME_UNVERIFIED"
        actual_uid, internal, length = alt.group(2), alt.group(1), alt.group(3)
    else:
        actual_uid, internal, length = match.groups()
    if actual_uid != uid or len(length)>6 or int(length)!=len(payload):
        return "UID_OR_LITERAL_UNVERIFIED", "UID_OR_LITERAL_UNVERIFIED"
    try:
        internal_bucket = date_bucket(dt.datetime.strptime(internal.decode("ascii").strip(),
                                                           "%d-%b-%Y %H:%M:%S %z"))
    except (ValueError, UnicodeError, OverflowError):
        internal_bucket = "INTERNALDATE_INVALID"
    return date_header_bucket(payload), internal_bucket


def gap_metadata(im, year, padded, folder, epoch, css, feishu):
    from collections import Counter
    targets = []
    for uid in padded:
        key = folder + "|" + epoch + "|" + uid.decode("ascii")
        if hashlib.sha256(key.encode()).hexdigest() not in feishu:
            targets.append((uid, "YEAR" if uid in year else "BOUNDARY",
                            "CSS_ONLY" if key in css else "NEITHER"))
    if len(targets)>GAP_CAP_PER_FOLDER:
        raise ValueError("GAP_TARGET_CAP_EXCEEDED")
    result = Counter()
    for uid, scope, sink in sorted(targets):
        header, internal = bound_gap_metadata(im, uid)
        result[(scope,sink,header,internal)] += 1
    return {"target_count": len(targets), "cap_per_folder": GAP_CAP_PER_FOLDER,
            "classifications":[{"scope":s,"sink":k,"header":h,"internaldate":d,"count":n}
                               for (s,k,h,d),n in sorted(result.items())],
            "original_header_identity_proved":False, "official_invoice_date_proved":False}


def mailbox_year(im, folder, role, keys, epoch_reader=selected_epoch, feishu_keys=None, probe_gaps=False):
    epoch, count = select_readonly(im, folder, epoch_reader)
    first = snapshot(im)
    next_epoch, next_count = select_readonly(im, folder, epoch_reader)
    second = snapshot(im)
    final_epoch, final_count = select_readonly(im, folder, epoch_reader)
    if epoch != next_epoch or epoch != final_epoch:
        raise ValueError("MAILBOX_EPOCH_CHANGED")
    if count != next_count or count != final_count or count != len(first[0]):
        raise ValueError("MAILBOX_COUNT_CHANGED")
    if first != second:
        raise ValueError("MAILBOX_UID_OR_DATE_SCOPE_CHANGED")
    _, year, padded = first
    covered = sum(folder + "|" + epoch + "|" + uid.decode("ascii") in keys for uid in year)
    padded_covered = sum(folder + "|" + epoch + "|" + uid.decode("ascii") in keys
                         for uid in padded)
    result = {"folder": role, "mailbox_total": count,
            "server_calendar_2026_uids": len(year),
            "server_calendar_2026_staging_covered": covered,
            "server_calendar_2026_not_in_staging": len(year) - covered,
            "padded_candidate_uids": len(padded),
            "padded_candidate_staging_covered": padded_covered,
            "boundary_extra_uids": len(padded - year)}
    if feishu_keys is not None:
        result.update(cross_sink(year, padded, folder, epoch, role, keys, feishu_keys))
    if probe_gaps:
        if feishu_keys is None:
            raise ValueError("GAP_FEISHU_REQUIRED")
        result["gap_metadata"] = gap_metadata(im, year, padded, folder, epoch, keys, feishu_keys)
        end_epoch, end_count = select_readonly(im, folder, epoch_reader)
        if end_epoch != epoch or end_count != count or snapshot(im) != first:
            raise ValueError("GAP_SOURCE_CHANGED")
    return result


def resolve_roles(entries):
    selectable = [(f, t) for f, t in entries
                  if not re.search(r"\\noselect\b", t.split(")", 1)[0])]
    inbox = [f for f, _ in selectable if f.upper() == "INBOX"]
    sent = [f for f, t in selectable if re.search(r"\\sent\b", t.split(")", 1)[0])
            or f.lower() in ("sent", "sent messages", "sent items")]
    if len(inbox) != 1 or len(sent) != 1 or inbox[0] == sent[0]:
        raise ValueError("MAILBOX_SCOPE_AMBIGUOUS")
    return (("INBOX", inbox[0]), ("SENT", sent[0]))


def read_keys(session, src):
    from urllib.parse import quote
    response = session.get(src.endpoint("/values/" + quote("'" + src.TAB + "'!A:A", safe="")),
                           params={"valueRenderOption": "UNFORMATTED_VALUE"}, timeout=90)
    response.raise_for_status()
    raw = response.json().get("values", [])
    if not raw or raw[0] != [src.COLS[0]]:
        raise ValueError("STAGING_SCHEMA")
    values = [str(row[0]) for row in raw[1:] if row and row[0]]
    if len(values) != len(set(values)):
        raise ValueError("DUPLICATE_STAGING_KEY")
    return set(values)


def cross_sink(year, padded, folder, epoch, role, css, feishu):
    """Current source key membership only; not a header/body certificate."""
    direction = {"INBOX": "INBOUND", "SENT": "OUTBOUND"}[role]
    counts = {"both": 0, "css_only": 0, "feishu_only": 0, "neither": 0}
    absent_padded = 0
    for uid in padded:
        key = folder + "|" + epoch + "|" + uid.decode("ascii")
        hashed = hashlib.sha256(key.encode("utf-8")).hexdigest()
        has_f = hashed in feishu
        if has_f and feishu[hashed] != direction:
            raise ValueError("FEISHU_DIRECTION_MISMATCH")
        absent_padded += not has_f
        if uid in year:
            has_c = key in css
            counts["both" if has_c and has_f else "css_only" if has_c
                   else "feishu_only" if has_f else "neither"] += 1
    if sum(counts.values()) != len(year):
        raise ValueError("CROSS_SINK_PARTITION")
    return {"server_calendar_cross_sink": counts,
            "server_calendar_feishu_covered": counts["both"] + counts["feishu_only"],
            "padded_candidate_not_in_feishu": absent_padded}


def feishu_key_snapshot(q, token, path):
    from urllib.parse import urlencode
    from collections import Counter
    fields = q.get_fields(token, path)
    names = Counter(x.get("field_name") for x in fields)
    if any(names[n] != 1 or not any(x.get("field_name") == n and x.get("type") == 1
                                   for x in fields) for n in ("Mail Key", "Direction")):
        raise ValueError("FEISHU_KEY_SCHEMA")
    keys, records, seen_pages = {}, set(), set()
    cursor, total, smoke = "", None, False
    for _ in range(1000):
        query = {"page_size": 500, "field_names": json.dumps(["Mail Key", "Direction"])}
        if cursor:
            query["page_token"] = cursor
        data = q.api("GET", path + "/records?" + urlencode(query), token,
                     action="year_scope_read_keys")
        observed, items, more = data.get("total"), data.get("items"), data.get("has_more")
        if (type(observed) is not int or observed < 0 or
                not isinstance(items, list) or type(more) is not bool):
            raise ValueError("FEISHU_PAGE_SHAPE")
        if total is not None and total != observed:
            raise ValueError("FEISHU_TOTAL_CHANGED")
        total = observed
        for item in items:
            rid, row = item.get("record_id"), item.get("fields")
            if not rid or rid in records or not isinstance(row, dict):
                raise ValueError("FEISHU_RECORD_ID")
            if set(row) - {"Mail Key", "Direction"}:
                raise ValueError("FEISHU_FIELD_PROJECTION_UNSUPPORTED")
            records.add(rid)
            key = q.plain_field(row.get("Mail Key")).strip()
            direction = q.plain_field(row.get("Direction")).strip()
            if key == q.SMOKE_KEY:
                if smoke:
                    raise ValueError("FEISHU_DUPLICATE_SMOKE")
                smoke = True
                continue
            if (not re.fullmatch(r"[0-9a-f]{64}", key) or key in keys
                    or direction not in ("INBOUND", "OUTBOUND")):
                raise ValueError("FEISHU_KEY_OR_DIRECTION")
            keys[key] = direction
        if not more:
            if len(records) != total:
                raise ValueError("FEISHU_PAGE_COUNT")
            return keys
        cursor = data.get("page_token")
        if not isinstance(cursor, str) or not cursor or cursor in seen_pages or not items:
            raise ValueError("FEISHU_PAGINATION")
        seen_pages.add(cursor)
    raise ValueError("FEISHU_PAGE_LIMIT")


def feishu_reader():
    import sys
    from pathlib import Path
    from urllib.parse import quote
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "feishu"))
    import qq_mail_ingest as q
    token, root = q.auth()
    table_id = q.find_table(token, root)
    if not table_id:
        raise ValueError("FEISHU_MAIL_TABLE_MISSING")
    path = root + "/tables/" + quote(table_id, safe="")
    return lambda: feishu_key_snapshot(q, token, path)


def run():
    import incremental_sync as src
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    credentials = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    read_feishu = checked("FEISHU_AUTH_TABLE", feishu_reader) if os.getenv('QQ_YEAR_CROSS_SINK') == 'YES' else None
    with AuthorizedSession(credentials) as session:
        keys = checked("CSS_FIRST", read_keys, session, src)
        feishu = checked("FEISHU_FIRST", read_feishu) if read_feishu else None
        im = checked("IMAP_CONNECT", imaplib.IMAP4_SSL, "imap.exmail.qq.com", 993, timeout=45)
        try:
            checked("IMAP_LOGIN", im.login, os.environ["CSS_QQ_MAIL_ADDRESS"], os.environ["CSS_QQ_MAIL_AUTH_CODE"])
            roles = checked("IMAP_ROLES", lambda: resolve_roles(src.folder_names(im)))
            results = [checked("IMAP_" + role, mailbox_year, im, folder, role, keys, feishu_keys=feishu,
                               probe_gaps=os.getenv("QQ_YEAR_GAP_METADATA")=="YES")
                       for role, folder in roles]
        except Exception:
            try:
                im.logout()
            except Exception:
                pass
            raise
        checked("IMAP_CLOSE", im.logout)
        if read_feishu and feishu != checked("FEISHU_SECOND", read_feishu):
            raise AuditFailure("COMPARE_FEISHU", ValueError("FEISHU_SNAPSHOT_CHANGED"))
        if keys != checked("CSS_SECOND", read_keys, session, src):
            raise AuditFailure("COMPARE_CSS", ValueError("STAGING_SNAPSHOT_CHANGED"))
    print("QQ_YEAR_UID_SCOPE " + json.dumps({
        "status": "CURRENT_SERVER_CALENDAR_OBSERVATION_ONLY",
        "folders": results, "year": 2026, "feishu_key_comparison": read_feishu is not None, "exact_kst_denominator_proved": False,
        "header_date_eligibility_proved": False, "historical_coverage_proved": False,
        "body_completeness_proved": False, "atomic_snapshot_proved": False,
        "source_writes": 0, "sheet_writes": 0, "cursor_writes": 0
    }, sort_keys=True))


if __name__ == "__main__":
    try:
        run()
    except AuditFailure as exc:
        print("QQ_YEAR_UID_SCOPE_HOLD " + json.dumps(exc.report, sort_keys=True))
        raise SystemExit(2) from None
    except Exception as exc:
        print("QQ_YEAR_UID_SCOPE_HOLD " + json.dumps(safe_failure("CONFIG", exc), sort_keys=True))
        raise SystemExit(2) from None
