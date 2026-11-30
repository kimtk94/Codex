#!/usr/bin/env python3
"""Bounded metadata-only proof for Backfill-only gaps. No approvals or writes."""
import imaplib
import datetime as dt
import json
import os
import re
from collections import Counter
from email.parser import BytesParser
from email.policy import default
from annual_gap_membership_audit import index, value, gross_krw
from qq_targeted_backfill_proof import resolve_epoch, valid_epoch, select_attachment_preflight
from mail_only_invoice_coverage_audit import original_proof, verify_backfill_freshness

MAX_TARGETS=64

def select_targets(gaps,extract,canonical,backfill,base):
    g=index(gaps,0,2,{0:"Invoice Number",2:"Gross KRW (VAT incl)"})
    e=index(extract,0,1,{0:"invoice_number",1:"amount_krw"})
    c=index(canonical,2,3,{2:"invoice_number",3:"amount_krw"})
    b=index(backfill,0,2,{0:"invoice_number",1:"issued_month",2:"amount_krw",
                         3:"amea_project_id",4:"h_project_id",5:"po_reference",
                         6:"imap_folder",7:"imap_uid",8:"filename",9:"evidence"})
    r=index(base,0,3,{0:"Invoice No",3:"Revenue KRW (Tax Invoice)"})
    targets={}
    for inv,row in g.items():
        amount=gross_krw(value(row,2))
        for table,col in ((e,1),(c,3),(b,2),(r,3)):
            if inv in table and gross_krw(value(table[inv],col))!=amount:
                raise ValueError("GAP_PROOF_AMOUNT_CONFLICT")
        if inv not in e and inv not in c and inv not in r and inv in b:
            targets[inv]=b[inv]
    if len(targets)>MAX_TARGETS:raise ValueError("GAP_PROOF_TARGET_LIMIT")
    return targets

def bound_header(status,rows,uid):
    if status!="OK" or not isinstance(rows,(list,tuple)) or len(rows)!=2:
        return None
    if not isinstance(rows[0],tuple) or len(rows[0])!=2 or rows[1]!=b")":
        return None
    frame,literal=rows[0]
    if not isinstance(frame,bytes) or not isinstance(literal,bytes):return None
    m=re.fullmatch(rb"[1-9][0-9]* \(UID ([1-9][0-9]*) BODY\[HEADER\.FIELDS \(FROM SUBJECT IN-REPLY-TO\)\] \{([0-9]+)\}",frame,re.I)
    if not m or m[1]!=uid.encode("ascii") or int(m[2])!=len(literal) or len(literal)>65536:
        return None
    msg=BytesParser(policy=default).parsebytes(literal,headersonly=True)
    if msg.defects or len(msg.get_all("From",[]))!=1 or len(msg.get_all("Subject",[]))!=1:
        return None
    return msg

def prove_one(im,inv,row):
    uid=value(row,7)
    filename=value(row,8)
    state=value(row,9)
    if (value(row,6)!="INBOX" or not valid_epoch(uid) or
        state not in ("FILENAME_PARSED","SUBJECT_CORROBORATED_FILENAME") or
        not all(value(row,i) for i in (3,4,5,8))):
        return "SOURCE_METADATA_HOLD"
    status,rows=im.uid("FETCH",uid,"(UID BODY.PEEK[HEADER.FIELDS (FROM SUBJECT IN-REPLY-TO)])")
    msg=bound_header(status,rows,uid)
    if msg is None:return "HEADER_UID_BINDING_HOLD"
    expected=(value(row,1),gross_krw(value(row,2)),value(row,3),state,uid,value(row,4),value(row,5))
    try:
        original_proof(msg,[filename],inv,expected)
    except (ValueError,TypeError):
        return "ORIGINAL_HEADER_OR_FILENAME_HOLD"
    status,rows=im.uid("FETCH",uid,"(UID BODYSTRUCTURE)")
    result,_,_=select_attachment_preflight(status,rows,uid,filename)
    if result=="PREFLIGHT_PART_CANDIDATE_ONLY":
        return "CURRENT_UID_BOUND_MIME_HOLD"
    if result=="PREFLIGHT_RESPONSE_UNSUPPORTED":
        result,_,_=select_attachment_preflight(status,rows,uid,filename,
                                                folded_name_diagnostic=True,allow_folded_pair=True)
        if result in ("PREFLIGHT_FOLDED_PAIR_CANDIDATE_ONLY","PREFLIGHT_FOLDED_NAME_CANDIDATE_ONLY"):
            return "FOLDED_MIME_CANDIDATE_HOLD"
    return "MIME_METADATA_HOLD"

def run_proof(targets,epoch,imap_factory=imaplib.IMAP4_SSL):
    if not valid_epoch(epoch):raise ValueError("GAP_PROOF_EPOCH_INVALID")
    counts=Counter()
    if not targets:return counts
    with imap_factory("imap.exmail.qq.com",993,timeout=60) as im:
        im.login(os.environ["CSS_QQ_MAIL_ADDRESS"],os.environ["CSS_QQ_MAIL_AUTH_CODE"])
        status,_=im.select("INBOX",readonly=True)
        if status!="OK" or resolve_epoch(im)!=epoch:raise ValueError("GAP_PROOF_EPOCH_MISMATCH")
        for inv,row in sorted(targets.items()):
            counts[prove_one(im,inv,row)]+=1
        status,_=im.select("INBOX",readonly=True)
        if status!="OK" or resolve_epoch(im)!=epoch:raise ValueError("GAP_PROOF_FINAL_EPOCH_MISMATCH")
    if sum(counts.values())!=len(targets):raise ValueError("GAP_PROOF_INCOMPLETE")
    return counts

def diagnostic_freshness(audits,now=None):
    """A stale inventory permits read-only diagnosis, never replay approval."""
    try:
        return verify_backfill_freshness(audits,now=now)
    except ValueError as exc:
        if str(exc)!="BACKFILL_AUDIT_STALE":
            raise
        candidates=[r for r in audits if str(r.get("year",""))=="2026"]
        latest=max(candidates,key=lambda r:str(r.get("last_run_utc") or ""))
        stamp=dt.datetime.fromisoformat(str(latest["last_run_utc"]).replace("Z","+00:00"))
        current=now if now is not None else dt.datetime.now(dt.timezone.utc)
        return {"status":"STALE_INVENTORY_DIAGNOSTIC_ONLY",
                "last_scan_utc":stamp.isoformat(),
                "age_hours":round((current-stamp).total_seconds()/3600,2)}

def main():
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    from unified_followup_sync import SRC,DST,get
    creds=service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    s=AuthorizedSession(creds)
    def sources():
        return [get(s,DST,"CSS Invoice Gap Review","A:L"),
                get(s,SRC,"CSS Tax Invoice Extract","A:L"),
                get(s,SRC,"CSS Tax Invoice List","A:N"),
                get(s,SRC,"QQ 2026 Invoice Backfill","A:K"),
                get(s,DST,"Revenue Invoice Base","A:R"),
                get(s,SRC,"QQ Backfill Cursor","A:H"),
                get(s,SRC,"QQ Backfill Audit","A:H")]
    before=sources()
    targets=select_targets(*before[:5])
    cursors=[dict(zip(before[5][0],row)) for row in before[5][1:]]
    audits=[dict(zip(before[6][0],row)) for row in before[6][1:]]
    cursor=[r for r in cursors if str(r.get("year"))=="2026" and r.get("folder")=="INBOX"]
    if len(cursor)!=1:raise ValueError("GAP_PROOF_CURSOR_SCOPE")
    freshness=diagnostic_freshness(audits)
    counts=run_proof(targets,str(cursor[0].get("uidvalidity","")))
    after=sources()
    if before!=after:raise ValueError("GAP_PROOF_SOURCE_DRIFT")
    print("QQ_GAP_ORIGINAL_METADATA "+json.dumps({
        "status":"STALE_INVENTORY_HOLD" if freshness["status"]!="SOURCE_FRESH" else ("HOLD" if targets else "NO_BACKFILL_ONLY_TARGETS"),
        "inventory_freshness":freshness,
        "target_count":len(targets),"classification":dict(counts),
        "historical_epoch_proved":0,"official_issue_date_proved":0,
        "approved_replays":0,"business_writes":0,"cursor_writes":0},sort_keys=True),flush=True)

if __name__=="__main__":
    try:main()
    except Exception as exc:
        # Never print raw mailbox responses or invoice identifiers.
        allowed={"GAP_PROOF_AMOUNT_CONFLICT","GAP_PROOF_TARGET_LIMIT",
                 "GAP_PROOF_CURSOR_SCOPE","GAP_PROOF_EPOCH_INVALID",
                 "GAP_PROOF_EPOCH_MISMATCH","GAP_PROOF_FINAL_EPOCH_MISMATCH",
                 "GAP_PROOF_INCOMPLETE","GAP_PROOF_SOURCE_DRIFT",
                 "GAP_AUDIT_SCHEMA","GAP_AUDIT_DUPLICATE_ID","GAP_AUDIT_INVALID_KRW_FORMAT",
                 "BACKFILL_AUDIT_SCHEMA_MISSING","BACKFILL_AUDIT_YEAR_MISSING",
                 "BACKFILL_AUDIT_NOT_COMPLETE","BACKFILL_AUDIT_TIMESTAMP_INVALID",
                 "BACKFILL_AUDIT_CLOCK_SKEW","IMAP_EPOCH_UNAVAILABLE"}
        reason=str(exc) if isinstance(exc,ValueError) and str(exc) in allowed else type(exc).__name__
        print("QQ_GAP_ORIGINAL_METADATA_BLOCK "+reason,flush=True)
        raise SystemExit(2)
