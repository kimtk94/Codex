#!/usr/bin/env python3
"""Read-only current INBOX/Sent UID audit; never modifies staging or cursors."""
import imaplib
import datetime as dt
import json
import os
import re
import urllib.parse

from qq_preview_diagnostic import validated_uid_search


def selected_epoch(im, folder):
    from qq_historical_invoice_backfill_2026_safe import resolve_uidvalidity
    return resolve_uidvalidity(im, folder)


def select_readonly(im, folder, epoch_reader):
    if not folder or any(c in folder for c in ('"', '\\', '\r', '\n', '\x00')):
        raise RuntimeError("MAILBOX_NAME_UNSUPPORTED")
    status, rows = im.select('"' + folder + '"', readonly=True)
    if status != "OK":
        raise RuntimeError("SELECT_FAILED")
    if (not isinstance(rows, (list, tuple)) or len(rows) != 1
            or not isinstance(rows[0], bytes)
            or not re.fullmatch(rb"0|[1-9][0-9]{0,9}", rows[0])
            or int(rows[0]) > 4294967295):
        raise RuntimeError("SELECT_COUNT_UNVERIFIED")
    return epoch_reader(im, folder), int(rows[0])



def scoped_uid_counts(uids, folder, epoch, keys, legacy_uids):
    """Legacy UID matching is provisional; never label it verified identity."""
    exact = {u for u in uids if folder + "|" + epoch + "|" + u.decode("ascii") in keys}
    provisional = {u for u in uids if u.decode("ascii") in legacy_uids}
    return {"imap_total": len(uids), "staging_exact": len(exact),
            "legacy_only_provisional": len(provisional - exact),
            "unmatched_both": len(uids - exact - provisional)}


def read_scoped_uids(im, all_uids, criteria):
    status, rows = im.uid("SEARCH", None, *criteria)
    found = validated_uid_search(status, rows)
    if not found.issubset(all_uids):
        raise RuntimeError("SCOPED_UID_NOT_IN_FULL_SET")
    status, rows = im.uid("SEARCH", None, *criteria)
    if validated_uid_search(status, rows) != found:
        raise RuntimeError("SCOPED_UID_SET_CHANGED")
    return found


def imap_day(day):
    months = ("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec")
    return f"{day.day:02d}-{months[day.month-1]}-{day.year:04d}"


def audit_scopes(today, role):
    # IMAP SINCE/BEFORE use server INTERNALDATE calendar dates, not Date headers.
    start = today - dt.timedelta(days=(today.weekday()-4)%7)
    scopes = {"internaldate_2026": ("SINCE", "01-Jan-2026", "BEFORE", "01-Jan-2027")}
    if role == "INBOX":
        scopes["current_week_approval_subject"] = (
            "SINCE", imap_day(start), "BEFORE", imap_day(start+dt.timedelta(days=7)),
            "SUBJECT", '"For Approval Quotation Alert"')
    return scopes


def mailbox_coverage(im, folder, role, keys, epoch_reader=selected_epoch, *, legacy_uids=None, scopes=None):
    epoch, count = select_readonly(im, folder, epoch_reader)
    status, rows = im.uid("SEARCH", None, "ALL")
    uids = validated_uid_search(status, rows)
    final_epoch, final_count = select_readonly(im, folder, epoch_reader)
    if final_epoch != epoch:
        raise RuntimeError("MAILBOX_EPOCH_CHANGED")
    if count != len(uids) or final_count != count:
        raise RuntimeError("MAILBOX_COUNT_CHANGED_OR_SEARCH_INCOMPLETE")
    # Equal counts can hide an expunge followed by a new delivery.
    # Compare a second complete UID set before publishing observed coverage.
    status, rows = im.uid("SEARCH", None, "ALL")
    if validated_uid_search(status, rows) != uids:
        raise RuntimeError("MAILBOX_UID_SET_CHANGED")
    missing = sum(folder + "|" + epoch + "|" + uid.decode("ascii") not in keys
                  for uid in uids)
    result = {"folder": role, "imap_total": len(uids),
              "staging_covered": len(uids) - missing, "not_in_staging": missing,
              "uidvalidity_present": True}
    if legacy_uids is not None:
        result["legacy_union"] = scoped_uid_counts(uids, folder, epoch, keys, legacy_uids)
        result["scopes"] = {}
        for label, criteria in (scopes or {}).items():
            found = read_scoped_uids(im, uids, criteria)
            result["scopes"][label] = scoped_uid_counts(found, folder, epoch, keys, legacy_uids)
        end_epoch, end_count = select_readonly(im, folder, epoch_reader)
        status, rows = im.uid("SEARCH", None, "ALL")
        if end_epoch != epoch or end_count != count or validated_uid_search(status, rows) != uids:
            raise RuntimeError("MAILBOX_CHANGED_DURING_SCOPED_AUDIT")
    return result


def audit():
    import incremental_sync as src
    from legacy_uid_full_coverage import read_legacy_keys
    s = src.authorize()
    q = urllib.parse.quote("'" + src.TAB + "'!A:A", safe="")
    raw = src.api(s, "GET", src.endpoint("/values/" + q)).get("values", [])
    if not raw or raw[0] != [src.COLS[0]]:
        raise RuntimeError("STAGING_SCHEMA_MISMATCH")
    keys = {str(r[0]) for r in raw[1:] if r and r[0]}
    legacy = read_legacy_keys(s)
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    with imaplib.IMAP4_SSL("imap.exmail.qq.com", 993, timeout=45) as im:
        im.login(os.environ["CSS_QQ_MAIL_ADDRESS"], os.environ["CSS_QQ_MAIL_AUTH_CODE"])
        folders = src.folder_names(im)
        selectable = [(f, t) for f, t in folders
                      if not re.search(r"\\noselect\b", t.split(")", 1)[0])]
        inbox = [f for f, _ in selectable if f.upper() == "INBOX"]
        sent = [f for f, t in selectable if
                re.search(r"\\sent\b", t.split(")", 1)[0])
                or f.lower() in ("sent messages", "sent", "sent items")]
        if len(inbox) != 1 or len(sent) != 1 or inbox[0] == sent[0]:
            raise RuntimeError("MAILBOX_SCOPE_AMBIGUOUS")
        results = [mailbox_coverage(im, folder, role, keys,
                   legacy_uids=legacy.get(role, set()), scopes=audit_scopes(today, role))
                   for role, folder in (("INBOX", inbox[0]), ("SENT", sent[0]))]
    print("QQ_FULL_MAILBOX_UID_COVERAGE " + json.dumps({
        "folders": results,
        "all_uids_in_staging": all(x["not_in_staging"] == 0 for x in results),
        "scope_note": "Current INBOX/Sent only; staging and legacy snapshots precede IMAP observation. Scoped dates use IMAP INTERNALDATE, not KST Date headers. Subject candidates are not approved events. Legacy lacks epoch; no atomic snapshot, MIME or historical archive completeness proof.",
        "source_writes": 0
    }, sort_keys=True))


if __name__ == "__main__":
    audit()
