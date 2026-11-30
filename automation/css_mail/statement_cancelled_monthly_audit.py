#!/usr/bin/env python3
"""Read-only candidate adjustments to original Invoice month, never tax reversal."""
import datetime as dt
import json
import re
from collections import defaultdict
from zoneinfo import ZoneInfo
from tax_invoice_extract import extract

KEY=re.compile(r"\bJ\d{3}-X\d+SC\d+-Z\d+\b",re.I)
CANCEL=re.compile(r"^\s*(?:❗\ufe0f?\s*)?(?:Notice:\s*)?Statement Cancelled\s*[–—-]",re.I)
ISSUED=re.compile(r"^\s*❗?\ufe0f?\s*Notice:\s*Invoice Issued\s*&\s*Statement Confirmed\b",re.I)
ALLOWED={"FILENAME_PARSED","VERIFIED_LEGACY_FILENAME","EXISTS_IN_LEGACY"}
KST=ZoneInfo("Asia/Seoul")

def cell(row,i):
    return str(row[i]).strip() if i<len(row) and row[i] is not None else ""

def timestamp(value):
    try:
        t=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
        return t if t.tzinfo is not None else None
    except (ValueError,AttributeError):
        return None

def exact_key(subject):
    matches=KEY.findall(subject)
    return matches[0].upper() if len(matches)==1 else None

def audit(mail,invoices):
    if not mail or mail[0][:17]!=["ingest_key","message_id","imap_uid","folder","uidvalidity","received_at","from_email","recipient_to","cc","subject","amea_numbers","h_project_numbers","sam_numbers","batch_numbers","fetched_at_utc","direction","in_reply_to"]:
        raise ValueError("CANCELLATION_MAIL_SCHEMA")
    if not invoices or invoices[0][:11]!=["invoice_number","amount_krw","project_id","h_project_number","po_reference","attachment_filename","subject","received_at","imap_uid","ingest_key","validation_status"]:
        raise ValueError("CANCELLATION_INVOICE_SCHEMA")
    cancelled=defaultdict(set)
    rejected=0
    for row in mail[1:]:
        subject=cell(row,9)
        if not CANCEL.match(subject):continue
        key=exact_key(subject)
        stamp=timestamp(cell(row,5))
        if (not key or not stamp or cell(row,3).upper()!="INBOX" or
            cell(row,6).lower()!="css@novogene-amea.com" or cell(row,15)!="INBOUND" or
            cell(row,16) or not cell(row,2).isdigit() or not cell(row,4).isdigit()):
            rejected+=1
            continue
        cancelled[key].add(stamp)
    by_key=defaultdict(dict)
    conflicts=set()
    numbers={}
    for row in invoices[1:]:
        subject=cell(row,6)
        key=exact_key(subject)
        if key not in cancelled or not ISSUED.match(subject) or cell(row,10) not in ALLOWED:
            continue
        number=cell(row,0)
        stamp=timestamp(cell(row,7))
        p=extract(cell(row,5))
        try: gross=int(cell(row,1))
        except ValueError:
            conflicts.add(key);continue
        if not (re.fullmatch(r"209126\d{6}",number) and stamp and p and
                p[0]==number and p[4]==gross and gross>0 and cell(row,8)):
            conflicts.add(key);continue
        record=(stamp,gross)
        identity=(key,record)
        if number in numbers and numbers[number]!=identity:
            conflicts.update((key,numbers[number][0]))
        numbers[number]=identity
        by_key[key][number]=record
    months=defaultdict(lambda:{"invoice_count":0,"candidate_gross_krw":0,"candidate_net_krw":0})
    ambiguous=unmatched=0
    for key,events in cancelled.items():
        matched=by_key.get(key,{})
        if key in conflicts or len(matched)>1 or len(events)>1:
            ambiguous+=1;continue
        if not matched:
            unmatched+=1;continue
        stamp,gross=next(iter(matched.values()))
        if stamp>=next(iter(events)):
            ambiguous+=1;continue
        month=stamp.astimezone(KST).strftime("%Y-%m")
        item=months[month]
        item["invoice_count"]+=1
        item["candidate_gross_krw"]+=gross
        item["candidate_net_krw"]+=(gross*10+5)//11
    return {"status":"REVIEW_ONLY","month_basis":"ORIGINAL_NOTICE_RECEIVED_KST",
            "cancelled_statement_keys":len(cancelled),"rejected_notices":rejected,
            "ambiguous_keys":ambiguous,"no_matching_invoice":unmatched,
            "candidate_adjustments_by_original_month":dict(sorted(months.items())),
            "official_tax_reversal_proved":0,"business_writes":0}

def main():
    import incremental_sync as css
    from unified_followup_sync import SRC,get
    session=css.authorize()
    # Full source columns: staging exceeds 10k rows.
    report=audit(get(session,SRC,"CSS Git Ingest","A:R"),
                 get(session,SRC,"CSS Tax Invoice Extract","A:L"))
    print("STATEMENT_CANCELLATION_MONTHLY_AUDIT "+json.dumps(report,sort_keys=True))

if __name__=="__main__":
    main()
