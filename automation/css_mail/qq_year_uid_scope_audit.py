#!/usr/bin/env python3
"""Read-only current mailbox UID denominator, not exact KST/Header-date coverage."""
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


def mailbox_year(im, folder, role, keys, epoch_reader=selected_epoch):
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
    return {"folder": role, "mailbox_total": count,
            "server_calendar_2026_uids": len(year),
            "server_calendar_2026_staging_covered": covered,
            "server_calendar_2026_not_in_staging": len(year) - covered,
            "padded_candidate_uids": len(padded),
            "padded_candidate_staging_covered": padded_covered,
            "boundary_extra_uids": len(padded - year)}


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


def run():
    import incremental_sync as src
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    credentials = service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    with AuthorizedSession(credentials) as session:
        keys = read_keys(session, src)
        with imaplib.IMAP4_SSL("imap.exmail.qq.com", 993, timeout=45) as im:
            im.login(os.environ["CSS_QQ_MAIL_ADDRESS"], os.environ["CSS_QQ_MAIL_AUTH_CODE"])
            roles = resolve_roles(src.folder_names(im))
            results = [mailbox_year(im, folder, role, keys) for role, folder in roles]
        if keys != read_keys(session, src):
            raise ValueError("STAGING_SNAPSHOT_CHANGED")
    print("QQ_YEAR_UID_SCOPE " + json.dumps({
        "status": "CURRENT_SERVER_CALENDAR_OBSERVATION_ONLY",
        "folders": results, "year": 2026, "exact_kst_denominator_proved": False,
        "header_date_eligibility_proved": False, "historical_coverage_proved": False,
        "body_completeness_proved": False, "atomic_snapshot_proved": False,
        "source_writes": 0, "sheet_writes": 0, "cursor_writes": 0
    }, sort_keys=True))


if __name__ == "__main__":
    try:
        run()
    except Exception:
        print("QQ_YEAR_UID_SCOPE status=SOURCE_OR_STABILITY_HOLD")
        raise SystemExit(2) from None
