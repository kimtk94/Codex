#!/usr/bin/env python3
"""Incremental Tencent Exmail -> private Google Sheet staging; metadata only.

Never sends mail, mutates IMAP folders, or logs customer data.
Existing CSS tabs remain untouched. Gmail is not used.
"""
import datetime as dt
import email
import email.header
import imaplib
import json
import os
import re
import sys
import time
import random
import urllib.parse
from email.parser import BytesParser
from email.policy import default

import requests
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

BOOK = os.environ.get("CSS_SHEET_ID", "1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY")
TAB = "CSS Git Ingest"
COLS = ["ingest_key","message_id","imap_uid","folder","uidvalidity","received_at","from_email",
        "recipient_to","cc","subject","amea_numbers","h_project_numbers","sam_numbers","batch_numbers",
        "fetched_at_utc","direction","in_reply_to","references"]
KST = dt.timezone(dt.timedelta(hours=9))

def api(s,method,url,*,request_timeout=45,**kw):
    # Retry only idempotent GET on explicit quota rejection. Never retry
    # POST/PUT/PATCH/DELETE or ambiguous transport failures here.
    method=method.upper()
    for attempt in range(4):
        res=s.request(method,url,timeout=request_timeout,**kw)
        if method != "GET" or res.status_code != 429 or attempt == 3:
            break
        retry_after = res.headers.get("Retry-After")
        delay = 10 * (2 ** attempt) + random.uniform(0, 3)
        if retry_after is not None:
            # Unsupported or overly long Retry-After: fail closed rather
            # than issue another request before the server permits it.
            if not retry_after.isascii() or not retry_after.isdigit() or len(retry_after) > 3:
                break
            delay = max(delay, int(retry_after))
            if delay > 60:
                break
        print("CSS_SHEETS_GET_QUOTA_RETRY attempt="+str(attempt+1)+
              " wait_seconds="+str(round(delay,2)),flush=True)
        time.sleep(delay)
    if not res.ok:
        try: reason=res.json().get("error",{}).get("status","UNKNOWN")
        except ValueError: reason="UNKNOWN"
        raise RuntimeError("Sheets "+method+" HTTP="+str(res.status_code)+" "+reason)
    return res.json() if res.content else {}

def authorize():
    raw=os.environ.get("GCP_SERVICE_ACCOUNT_JSON","")
    if not raw: raise RuntimeError("Missing GCP_SERVICE_ACCOUNT_JSON in TaehoonServer")
    cred=service_account.Credentials.from_service_account_info(
        json.loads(raw),scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return AuthorizedSession(cred)

def endpoint(suffix=""):
    return "https://sheets.googleapis.com/v4/spreadsheets/"+BOOK+suffix

def ingest_mode():
    """Read-only plan is opt-in; preserve existing scheduled ingestion semantics."""
    mode = os.environ.get("CSS_MAIL_MODE", "apply").strip().lower()
    if mode not in ("apply", "plan"):
        raise RuntimeError("CSS_MAIL_MODE_INVALID")
    return mode


def check_tab_readonly(s):
    """Validate an already provisioned sheet without creating or editing it."""
    rng=urllib.parse.quote("'"+TAB+"'!A1:R1",safe="")
    values=api(s,"GET",endpoint("/values/"+rng)).get("values",[])
    if not values or values[0]!=COLS:
        raise RuntimeError("CSS_MAIL_PLAN_STAGING_HEADER_INVALID")
    return True


def ensure_tab(s):
    meta=api(s,"GET",endpoint()+"?fields=sheets.properties.title")
    found={x["properties"]["title"] for x in meta.get("sheets",[])}
    if TAB not in found:
        api(s,"POST",endpoint(":batchUpdate"),json={"requests":[{"addSheet":{"properties":{
            "title":TAB,"gridProperties":{"frozenRowCount":1}}}}]})
    rng=urllib.parse.quote("'"+TAB+"'!A1:R1",safe="")
    rows=api(s,"GET",endpoint("/values/"+rng)).get("values",[])
    if not rows:
        api(s,"PUT",endpoint("/values/"+rng)+"?valueInputOption=RAW",
            json={"values":[COLS]})
    elif rows[0]==COLS[:-2]:
        extra=urllib.parse.quote("'"+TAB+"'!Q1:R1",safe="")
        api(s,"PUT",endpoint("/values/"+extra)+"?valueInputOption=RAW",json={"values":[COLS[-2:]]})
    elif rows[0]!=COLS:
        raise RuntimeError("Staging header mismatch; aborting to protect existing data")

def existing_keys(s):
    # Scan just one narrow key column, not customer data; bounded to 100k rows.
    rng=urllib.parse.quote("'"+TAB+"'!A2:A100000",safe="")
    rows=api(s,"GET",endpoint("/values/"+rng)).get("values",[])
    return {r[0] for r in rows if r and r[0]}

def folder_names(im):
    status, rows = im.list()
    if status != "OK":
        raise RuntimeError("IMAP LIST failed")
    found = []
    for raw in rows or []:
        val = raw.decode("utf-8", "replace")
        match = re.search(r' (?:"([^"]+)"|([^ "]+))$', val)
        if match:
            found.append((match.group(1) or match.group(2), val.lower()))
    return found

def decode_address(raw):
    from email.utils import getaddresses
    return ", ".join(addr.lower() for _,addr in getaddresses([str(raw or "")]) if addr)[:1000]

def date_str(raw):
    try:
        value=email.utils.parsedate_to_datetime(str(raw))
        return value.isoformat() if value else ""
    except (ValueError,TypeError,IndexError):
        return ""

def pattern(p, value):
    return ", ".join(sorted(set(re.findall(p,value,re.I))))

def message_id_diagnostic(msg, parsed):
    """Aggregate-only observation of parser loss; never repair or bind an ID."""
    raw=[v for k,v in msg.raw_items() if k.lower()=="message-id"]
    if not raw:
        return "MISSING_HEADER"
    if len(raw)!=1:
        return "DUPLICATE_HEADER"
    if not raw[0].strip():
        return "EMPTY_HEADER"
    # Whitespace comparison is diagnostic only, never a stored identity.
    original=re.sub(r"\s+","",raw[0]).strip("<>")
    observed=re.sub(r"\s+","",parsed).strip("<>")
    if (observed and len(observed)<len(original)
            and original.startswith(observed) and "@" in original
            and "@" not in observed):
        return "PARSER_PREFIX_LOSS"
    if getattr(msg.get("Message-ID"),"defects",()):
        return "PARSER_DEFECT_REVIEW"
    if len(parsed)>300:
        return "LENGTH_CAP_REVIEW"
    if not observed:
        return "EMPTY_PARSED_REVIEW"
    return "NO_OBSERVED_LOSS"


def message_id_review_disposition(msg, parsed):
    """Review-only conservative syntax eligibility, never synthesize an ID."""
    reason=message_id_diagnostic(msg,parsed)
    if reason in ("MISSING_HEADER","EMPTY_HEADER"):
        return "PRESERVE_MISSING"
    if reason!="NO_OBSERVED_LOSS" or getattr(msg,"defects",()):
        return "MALFORMED_OR_TRUNCATED_REVIEW"
    raw=[v for k,v in msg.raw_items() if k.lower()=="message-id"]
    # Conservative ASCII subset; other valid RFC forms may require review.
    atom=r"[A-Za-z0-9!#$%&'*+/=?^_|~-]+"
    local=atom+r"(?:\."+atom+r")*"
    domain=r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    pattern=r"<"+local+"@"+domain+r"(?:\."+domain+r")*>"
    if len(raw)!=1 or raw[0].strip()!=parsed or not re.fullmatch(pattern,parsed):
        return "SYNTAX_OR_RAW_DIFFERENCE_REVIEW"
    return "EXACT_SYNTAX_CANDIDATE_ONLY"


def collect(im, folder, direction, seen, limit):
    status,_=im.select('"'+folder.replace('"','')+'"',readonly=True)
    if status!="OK": raise RuntimeError("IMAP folder select failed")
    status,uv=im.response("UIDVALIDITY")
    if not uv or not uv[0]: raise RuntimeError("UIDVALIDITY unavailable")
    uidvalidity=uv[0].decode("ascii","replace")
    days=int(os.environ.get("CSS_IMAP_SCAN_DAYS","60"))
    if days<1 or days>60: raise RuntimeError("Scan days out of bounds (1..60)")
    date=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=days)).strftime("%d-%b-%Y")
    status,hit=im.uid("SEARCH",None,"SINCE",date)
    if status!="OK": raise RuntimeError("IMAP UID search failed")
    ids=(hit[0] or b"").split()
    # A 60-day mailbox can be much larger than one Actions run.
    # Reserve most slots for recent mail, then fill remaining slots from the
    # oldest uncollected historical messages. Existing keys are persistent.
    fresh_date=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=3)).strftime("%d-%b-%Y")
    status,recent_hit=im.uid("SEARCH",None,"SINCE",fresh_date)
    if status!="OK": raise RuntimeError("IMAP fresh UID search failed")
    recent_set=set((recent_hit[0] or b"").split())
    unseen=[uid for uid in ids if folder+"|"+uidvalidity+"|"+uid.decode("ascii") not in seen]
    # A bounded per-folder batch is required to fit the 10-minute job timeout.
    per_run=min(max(1,int(os.environ.get("CSS_IMAP_BATCH_PER_FOLDER","120"))),300)
    reserve=max(1,per_run*2//3)
    recent=[uid for uid in unseen if uid in recent_set]
    historical=[uid for uid in unseen if uid not in recent_set]
    selected=recent[-reserve:]
    slots=per_run-len(selected)
    selected+=historical[:slots]
    slots=per_run-len(selected)
    if slots:
        used=set(selected)
        selected+=[uid for uid in recent if uid not in used][-slots:]
    print("CSS_BACKFILL folder="+direction+" pending="+str(len(unseen))+
          " selected="+str(len(selected))+" recent="+str(len(recent))+
          " historical="+str(len(historical)),flush=True)
    output=[]
    diagnostic_counts={}
    disposition_counts={}
    observe_headers=ingest_mode()=="plan"
    for uid in selected:
        key=folder+"|"+uidvalidity+"|"+uid.decode("ascii")
        status,body=im.uid("FETCH",uid,"(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID IN-REPLY-TO REFERENCES DATE FROM TO CC SUBJECT)])")
        if status!="OK": raise RuntimeError("IMAP header fetch failed")
        payload=next((r[1] for r in body if isinstance(r,tuple) and isinstance(r[1],bytes)),None)
        if payload is None: raise RuntimeError("IMAP missing header data")
        msg=BytesParser(policy=default).parsebytes(payload,headersonly=True)
        subject=str(msg.get("Subject",""))[:500]
        now=dt.datetime.now(dt.timezone.utc).isoformat()
        parsed_id=str(msg.get("Message-ID",""))
        if observe_headers:
            reason=message_id_diagnostic(msg,parsed_id)
            diagnostic_counts[reason]=diagnostic_counts.get(reason,0)+1
            disposition=message_id_review_disposition(msg,parsed_id)
            disposition_counts[disposition]=disposition_counts.get(disposition,0)+1
        row=[key,parsed_id[:300],uid.decode("ascii"),folder,uidvalidity,
             date_str(msg.get("Date")) ,decode_address(msg.get("From")),
             decode_address(msg.get("To")),decode_address(msg.get("Cc")),subject,
             pattern(r"AMEA\d{7,}",subject),pattern(r"\bH[- ]?\d{5,}\b",subject),
             pattern(r"\bSAM[- ]?\d{4,}\b",subject),pattern(r"\bBATCH[- ]?\d{4,}\b",subject),
             now,direction,str(msg.get("In-Reply-To",""))[:500],str(msg.get("References",""))[:2000]]
        output.append(row)
    if observe_headers:
        print("CSS_MESSAGE_ID_DIAGNOSTIC "+json.dumps({"direction":direction,
              "observed_headers":len(output),"counts":diagnostic_counts,
              "scope":"NEW_SELECTED_HEADERS_ONLY","identity_certified":False,
              "review_dispositions":disposition_counts},
              sort_keys=True),flush=True)
    return output

def historical_candidates(stage, legacy):
    """Overlap only; Legacy UID has no epoch and remains provisional."""
    if not stage or stage[0]!=COLS or not legacy or not legacy[0]:
        raise RuntimeError("HISTORICAL_SCHEMA_HOLD")
    names=[re.sub(r"[^a-z0-9]","",str(x).lower()) for x in legacy[0]]
    if names.count("uid")!=1 or names.count("messageid")!=1:
        raise RuntimeError("HISTORICAL_LEGACY_SCHEMA_HOLD")
    u,m=names.index("uid"),names.index("messageid")
    old={}
    for row in legacy[1:]:
        if not row or not any(str(x).strip() for x in row):continue
        key=str(row[u] if u<len(row) else "").strip()
        hit=re.fullmatch(r"(?:(INBOX|SENT):)?([1-9][0-9]*)",key,re.I)
        if not hit:continue
        k=((hit[1] or "INBOX").upper(),hit[2])
        value=str(row[m] if m<len(row) else "").strip()
        if k in old:old[k]=None
        else:old[k]=value
    targets=[]
    keys=set()
    for row in stage[1:]:
        if not row or not any(str(x).strip() for x in row):continue
        if len(row)<5:raise RuntimeError("HISTORICAL_STAGE_ROW_HOLD")
        key,mid,uid,folder,epoch=map(str,row[:5])
        if (key in keys or not re.fullmatch(r"[1-9][0-9]*",uid)
                or not re.fullmatch(r"[1-9][0-9]*",epoch)
                or key!=folder+"|"+epoch+"|"+uid):
            raise RuntimeError("HISTORICAL_STAGE_KEY_HOLD")
        keys.add(key)
        logical="INBOX" if folder=="INBOX" else ("SENT" if len(row)>15 and row[15]=="OUTBOUND" else "")
        prior=old.get((logical,uid))
        if prior is None:continue
        a=mid.strip().strip("<>")
        b=re.sub(r"\s+","",prior).strip("<>")
        if not a and not b:kind="BOTH_BLANK"
        elif len(a)==26 and "@" not in a and len(b)>len(a) and b.startswith(a) and "@" in b:kind="PREFIX_CONFLICT"
        else:continue
        targets.append((folder,epoch,uid,kind,mid,prior))
    if len(targets)>66:
        raise RuntimeError("HISTORICAL_TARGET_LIMIT_HOLD")
    return targets


def historical_header_result(status, rows, uid, kind, staged, legacy):
    """Exact UID+literal binding; no raw metadata returned."""
    if status!="OK" or not isinstance(rows,(list,tuple)) or len(rows)!=2 or rows[1]!=b")":
        return "HEADER_BINDING_HOLD"
    item=rows[0]
    if not isinstance(item,tuple) or len(item)!=2:return "HEADER_BINDING_HOLD"
    frame,raw=item
    if not isinstance(frame,bytes) or not isinstance(raw,bytes):return "HEADER_BINDING_HOLD"
    match=re.fullmatch(rb"[1-9][0-9]* \(UID ([1-9][0-9]*) BODY\[HEADER\.FIELDS \(MESSAGE-ID\)\] \{([0-9]+)\}",frame,re.I)
    if not match or match[1]!=uid.encode("ascii") or int(match[2])!=len(raw) or len(raw)>65536:
        return "HEADER_BINDING_HOLD"
    msg=BytesParser(policy=default).parsebytes(raw,headersonly=True)
    if msg.defects:return "MESSAGE_PARSE_HOLD"
    parsed=str(msg.get("Message-ID",""))
    reason=message_id_diagnostic(msg,parsed)
    if kind=="BOTH_BLANK":
        if reason in ("MISSING_HEADER","EMPTY_HEADER"):return "ORIGINAL_ABSENT_OR_EMPTY"
        return "ORIGINAL_NONBLANK_OR_DEFECT_REVIEW"
    if kind!="PREFIX_CONFLICT":return "UNKNOWN_TARGET_HOLD"
    originals=[v for k,v in msg.raw_items() if k.lower()=="message-id"]
    if (reason=="PARSER_PREFIX_LOSS" and len(originals)==1
            and re.sub(r"\s+","",originals[0]).strip("<>")==re.sub(r"\s+","",legacy).strip("<>")
            and parsed.strip().strip("<>")==staged.strip().strip("<>")):
        return "ORIGINAL_REPRODUCES_STAGING_PREFIX"
    return "ORIGINAL_PREFIX_NOT_REPRODUCED_REVIEW"


def historical_preview():
    if ingest_mode()!="plan":raise RuntimeError("HISTORICAL_PLAN_REQUIRED")
    creds=service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    session=AuthorizedSession(creds)
    def snapshot():
        meta=api(session,"GET",endpoint()+"?fields=sheets.properties(title,gridProperties(rowCount,columnCount))")
        bounds={}
        for x in meta.get("sheets",[]):
            p=x.get("properties",{})
            name=p.get("title")
            if name not in (TAB,"All Emails"):continue
            count=p.get("gridProperties",{}).get("rowCount")
            width=p.get("gridProperties",{}).get("columnCount")
            if name in bounds or type(count) is not int or not 1<=count<=100000 or type(width) is not int or width<(18 if name==TAB else 14):
                raise RuntimeError("HISTORICAL_GRID_HOLD")
            bounds[name]=count
        if set(bounds)!={TAB,"All Emails"}:raise RuntimeError("HISTORICAL_GRID_HOLD")
        def read(name,last):
            q=urllib.parse.quote("'"+name+"'!A1:"+last+str(bounds[name]),safe="")
            return api(session,"GET",endpoint("/values/"+q)).get("values",[])
        return historical_candidates(read(TAB,"R"),read("All Emails","N"))
    targets=snapshot()
    counts={}
    def count(code):counts[code]=counts.get(code,0)+1
    if targets:
        with imaplib.IMAP4_SSL("imap.exmail.qq.com",993,timeout=45) as im:
            im.login(os.environ["CSS_QQ_MAIL_ADDRESS"],os.environ["CSS_QQ_MAIL_AUTH_CODE"])
            sent=[f for f,t in folder_names(im) if "\\sent" in t or f.lower() in ("sent messages","sent","sent items")]
            if len(sent)!=1:raise RuntimeError("HISTORICAL_SENT_MAPPING_HOLD")
            def epoch_for(folder):
                status,_=im.select('"'+folder.replace('"','')+'"',readonly=True)
                if status!="OK":raise RuntimeError("HISTORICAL_SELECT_HOLD")
                _,uv=im.response("UIDVALIDITY")
                if not uv or len(uv)!=1 or not isinstance(uv[0],bytes) or not re.fullmatch(rb"[1-9][0-9]*",uv[0]):
                    raise RuntimeError("HISTORICAL_EPOCH_HOLD")
                return uv[0].decode("ascii")
            for folder in sorted({x[0] for x in targets}):
                if folder not in ("INBOX",sent[0]):
                    for x in targets:
                        if x[0]==folder:count("FOLDER_MAPPING_HOLD")
                    continue
                epoch=epoch_for(folder)
                for f,saved,uid,kind,mid,prior in targets:
                    if f!=folder:continue
                    if saved!=epoch:count("EPOCH_MISMATCH_HOLD");continue
                    status,rows=im.uid("FETCH",uid,"(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
                    count(historical_header_result(status,rows,uid,kind,mid,prior))
                if epoch_for(folder)!=epoch:raise RuntimeError("HISTORICAL_EPOCH_CHANGED")
            im.logout()
    if targets!=snapshot() or sum(counts.values())!=len(targets):
        raise RuntimeError("HISTORICAL_SNAPSHOT_CHANGED")
    print("CSS_HISTORICAL_MESSAGE_ID_PREVIEW "+json.dumps({
        "targets":len(targets),"prefix_conflicts":sum(x[3]=="PREFIX_CONFLICT" for x in targets),
        "both_blank":sum(x[3]=="BOTH_BLANK" for x in targets),"counts":counts,
        "legacy_identity_certified":False,"source_writes":0,"target_writes":0,
        "mail_sent":0},sort_keys=True),flush=True)


def historical_preview_entry():
    try:
        historical_preview()
    except Exception as exc:
        allowed={"HISTORICAL_SCHEMA_HOLD","HISTORICAL_LEGACY_SCHEMA_HOLD",
                 "HISTORICAL_STAGE_ROW_HOLD","HISTORICAL_STAGE_KEY_HOLD",
                 "HISTORICAL_TARGET_LIMIT_HOLD","HISTORICAL_GRID_HOLD",
                 "HISTORICAL_SENT_MAPPING_HOLD","HISTORICAL_SELECT_HOLD",
                 "HISTORICAL_EPOCH_HOLD","HISTORICAL_EPOCH_CHANGED",
                 "HISTORICAL_SNAPSHOT_CHANGED","HISTORICAL_PLAN_REQUIRED"}
        reason=str(exc) if type(exc) is RuntimeError and str(exc) in allowed else "HISTORICAL_UNCLASSIFIED_HOLD"
        print("CSS_HISTORICAL_MESSAGE_ID_HOLD="+reason,flush=True)
        raise SystemExit(2) from None


def main():
    mode=ingest_mode()
    # Check Sheets access BEFORE retrieving customer metadata.
    print("CSS_SYNC_STAGE: google_auth", flush=True)
    s=authorize()
    print("CSS_SYNC_STAGE: sheet_access", flush=True)
    if mode=="plan":
        check_tab_readonly(s)
    else:
        ensure_tab(s)
    print("CSS_SYNC_STAGE: staging_ready mode="+mode, flush=True)
    seen=existing_keys(s)
    user=os.environ["CSS_QQ_MAIL_ADDRESS"]
    password=os.environ["CSS_QQ_MAIL_AUTH_CODE"]
    limit=int(os.environ.get("CSS_IMAP_MAX_FOLDER_SCAN","1500"))
    collected=[]
    print("CSS_SYNC_STAGE: qq_connect", flush=True)
    with imaplib.IMAP4_SSL("imap.exmail.qq.com",993,timeout=45) as im:
        im.login(user,password)
        print("CSS_SYNC_STAGE: qq_authenticated", flush=True)
        folders=folder_names(im)
        sent=next((f for f,t in folders if "\\sent" in t or f.lower() in
                   ("sent messages","sent","sent items")),None)
        if not sent:
            raise RuntimeError("Sent folder mapping missing; check IMAP LIST and Exmail special-use names")
        print("CSS_SYNC_STAGE: folders_resolved", flush=True)
        collected+=collect(im,"INBOX","INBOUND",seen,limit)
        collected+=collect(im,sent,"OUTBOUND",seen,limit)
        im.logout()
    # Read again to prevent replay after partial success. Concurrency is serialized
    # by GitHub Actions, and old data is never overwritten.
    print("CSS_SYNC_STAGE: headers_collected", flush=True)
    seen=existing_keys(s)
    new=[r for r in collected if r[0] not in seen]
    if mode=="plan":
        print("CSS_MAIL_PLAN_STATUS="+("SINK_LAG" if new else "NO_NEW_HEADERS")+
              " recent_scope_60d=1 historic_full_coverage=UNVERIFIED",flush=True)
        print("CSS_MAIL_PLAN_PASS pending_new="+str(len(new))+
              " existing_keys="+str(len(seen))+
              " fetched_headers="+str(len(collected))+
              " original_imap_read_only=1 sheets_reads_only=1"+
              " no_business_writes=1 no_mail_sent=1",flush=True)
        return
    if new:
        rng=urllib.parse.quote("'"+TAB+"'!A:R",safe="")
        api(s,"POST",endpoint("/values/"+rng+":append")+"?valueInputOption=RAW&insertDataOption=INSERT_ROWS",
            json={"values":new})
    print("CSS_SYNC_STAGE: sheet_write_complete", flush=True)
    print("CSS_MAIL_SYNC_PASS new="+str(len(new))+" existing_keys="+str(len(seen))+
          " fetched_headers="+str(len(collected))+" direction=both")
if __name__=="__main__":
    try: main()
    except Exception as e:
        print("CSS_MAIL_SYNC_FAILED "+str(e) if isinstance(e,RuntimeError) else
              "CSS_MAIL_SYNC_FAILED "+type(e).__name__,file=sys.stderr)
        sys.exit(1)
