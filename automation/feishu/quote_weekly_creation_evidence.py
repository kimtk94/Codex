#!/usr/bin/env python3
"""Read-only Created Date comparison against receipt-verified detailed Quote Report.

Existing G:H source parity is a separate contract. Only exact immutable Quote
ID / unique QID bridges and consistent dates on every detail line contribute.
A missing report line never proves zero, missing approval, or inactive status.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import urllib.parse as up
from collections import Counter,defaultdict

import quote_weekly_source_parity as parity
from global_relationship_coverage import quote18,FORMATS
from sfdc_quote_report_bridge import (
    LINE_TAB,AUDIT_TAB,HEAD_TAB,verify_qq_process_report_audit,
    ReportSourceError,SHEET as REPORT_SHEET)

SPECS=((parity.WEEKLY,"H",8),(parity.APPROVALS,"F",6),
       (LINE_TAB,"Y",25),(AUDIT_TAB,"J",10),(HEAD_TAB,"O",15))
CSS_BOOK="1753nq7_zX-6ae7srmJryHrFECEG5L9Mjf7JvjrbFxVY"
CSS_DATE_SPECS=(("Quotation Approval List","W",23),("Quotation Approval Auto","L",12))
BRIDGE_SPECS=((LINE_TAB,"Y",25),(AUDIT_TAB,"J",10),
              ("SFDC Email Opportunities Raw","O",15),
              ("SFDC Verified Relations","O",15),("SFDC Quote Link Review","H",8),
              ("SFDC 3Report Quote Bridge","H",8),(HEAD_TAB,"O",15))
ID_STATES=(
    "ID_FORMAT_REVIEW","ID_ALIAS_OR_WEEK_CONFLICT","APPROVAL_DATE_REVIEW",
    "HEADER_ID_MISSING","HEADER_ID_OR_QID_AMBIGUOUS","APPROVAL_QID_CONFLICT",
    "DETAIL_ROWS_MISSING","DETAIL_DATE_MISSING_OR_INVALID","DETAIL_DATE_CONFLICT",
    "CREATED_AFTER_APPROVAL_OR_RECEIPT","SAME_WEEK_REPORT_DATE","EARLIER_WEEK_REPORT_DATE")
WEEK_STATES=("NO_APPROVAL_EVIDENCE","DETAIL_COVERAGE_INCOMPLETE",
             "H_SOURCE_MISSING","H_SOURCE_INVALID_OR_MISMATCH","H_REPORT_DATE_PARITY")
KNOWN=set(ID_STATES[-2:])
APPROVAL_DATE_REASONS=("APPROVAL_DATE_EMPTY","APPROVAL_DATE_NON_ISO_FORMAT",
    "APPROVAL_DATE_ISO_DATETIME_VARIANT","APPROVAL_DATE_INVALID",
    "APPROVAL_DATE_OUTSIDE_WEEK")


def approval_date_reason(value,first,last):
    """Classify without exposing date literals or relaxing the parser."""
    raw=txt(value)
    parsed=day(value,approval=True)
    if not raw:
        return "APPROVAL_DATE_EMPTY"
    if parsed is not None:
        return "" if first<=parsed<=last else "APPROVAL_DATE_OUTSIDE_WEEK"
    if re.fullmatch(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4}(?:[ T].*)?",raw):
        return "APPROVAL_DATE_NON_ISO_FORMAT"
    if re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T]",raw):
        try:
            dt.datetime.fromisoformat(raw.removesuffix(" KST").replace("Z","+00:00"))
        except ValueError:
            return "APPROVAL_DATE_INVALID"
        return "APPROVAL_DATE_ISO_DATETIME_VARIANT"
    return "APPROVAL_DATE_INVALID"



class CreationAuditError(RuntimeError):
    pass


def fail(code):
    raise CreationAuditError(code)


def txt(v):
    return str(v if v is not None else "").strip()


def day(value,approval=False):
    s=txt(value)
    if approval:
        # The Approval KST ledger uses local ISO day or local datetime.
        # Do not silently reinterpret arbitrary timezone or locale formats.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}:\d{2}(?: KST)?)?",s):
            return None
        try:
            if len(s)>10:
                return dt.datetime.fromisoformat(s.removesuffix(" KST")).date()
            return dt.date.fromisoformat(s)
        except ValueError:
            return None
    for fmt,pattern in (("%Y-%m-%d",r"\d{4}-\d{2}-\d{2}"),
                        ("%m/%d/%Y",r"\d{1,2}/\d{1,2}/\d{4}")):
        if re.fullmatch(pattern,s):
            try:return dt.datetime.strptime(s,fmt).date()
            except ValueError:return None
    return None


def rowdict(matrix,required):
    if (not matrix or not isinstance(matrix[0],list)
            or len(matrix[0])!=len(set(matrix[0])) or not set(required)<=set(matrix[0])):
        fail("CREATION_SOURCE_SCHEMA")
    headers=matrix[0]
    rows=[]
    for row in matrix[1:]:
        if not isinstance(row,list) or len(row)>len(headers):
            fail("CREATION_SOURCE_ROW_SHAPE")
        if any(txt(v) for v in row):
            rows.append(dict(zip(headers,row+[""]*(len(headers)-len(row)))))
    return rows,headers


def catalog(session,specs=SPECS,book=parity.SHEET):
    if book not in (parity.SHEET,CSS_BOOK) or parity.SHEET!=REPORT_SHEET:
        fail("CREATION_SOURCE_BOOK")
    response=session.get("https://sheets.googleapis.com/v4/spreadsheets/"+book,
        params={"fields":"spreadsheetId,sheets(properties(title,sheetId,gridProperties))"},timeout=45)
    if not response.ok:
        fail("CREATION_CATALOG_HTTP_"+str(response.status_code))
    body=response.json()
    if not isinstance(body,dict) or body.get("spreadsheetId")!=book:
        fail("CREATION_SOURCE_BOOK")
    wanted={tab:width for tab,_,width in specs}
    found={}
    for sheet in body.get("sheets",[]):
        prop=sheet.get("properties",{})
        tab=prop.get("title")
        if tab not in wanted:continue
        grid=prop.get("gridProperties",{})
        sid,n,w=prop.get("sheetId"),grid.get("rowCount"),grid.get("columnCount")
        if (tab in found or type(sid) is not int or sid<0 or type(n) is not int
                or not 1<=n<=10000 or type(w) is not int or w<wanted[tab]):
            fail("CREATION_GRID_BOUND")
        found[tab]=(sid,n,w)
    if set(found)!=set(wanted) or len({v[0] for v in found.values()})!=len(wanted):
        fail("CREATION_GRID_IDENTITY")
    return found


def observe(session,specs=SPECS,book=parity.SHEET):
    before=catalog(session,specs,book)
    ranges=["'"+tab+"'!A1:"+col+str(before[tab][1]) for tab,col,_ in specs]
    query=up.urlencode([("ranges",r) for r in ranges]+
                       [("majorDimension","ROWS"),("valueRenderOption","FORMATTED_VALUE")])
    response=session.get("https://sheets.googleapis.com/v4/spreadsheets/"+book+
                         "/values:batchGet?"+query,timeout=90)
    if not response.ok:
        fail("CREATION_VALUES_HTTP_"+str(response.status_code))
    body=response.json()
    if not isinstance(body,dict) or body.get("spreadsheetId")!=book:
        fail("CREATION_BATCH_BOOK")
    values=body.get("valueRanges")
    if not isinstance(values,list) or len(values)!=len(specs):
        fail("CREATION_BATCH_INCOMPLETE")
    result=[]
    for item,(tab,col,width) in zip(values,specs):
        if not isinstance(item,dict) or item.get("majorDimension")!="ROWS":
            fail("CREATION_BATCH_RANGE")
        title,sep,address=txt(item.get("range")).rpartition("!")
        if (not sep or title not in (tab,"'"+tab+"'")
                or address!="A1:"+col+str(before[tab][1])):
            fail("CREATION_BATCH_RANGE")
        rows=item.get("values",[])
        if (not isinstance(rows,list) or len(rows)>before[tab][1]
                or any(not isinstance(r,list) or len(r)>width for r in rows)):
            fail("CREATION_BATCH_ROWS")
        result.append(rows)
    if catalog(session,specs,book)!=before:
        fail("CREATION_GRID_CHANGED")
    return before,result


def summarize(weekly,approvals,detail,audit,headers):
    coverage=parity.audit(weekly,approvals)
    if coverage["source_conflicts"]:
        fail("CREATION_G_PARITY_HOLD")
    detail_rows,detail_head=rowdict(detail,("SFDC Quotation ID","Created Date"))
    proof=verify_qq_process_report_audit((detail_rows,detail_head),
        rowdict(audit,("Entity","Source Received KST","Content SHA256")))
    receipt=day(proof["received_kst"],approval=True)
    if receipt is None:
        fail("CREATION_RECEIPT_DATE")
    head_rows,_=rowdict(headers,("AMEA Quotation ID","Salesforce Record ID"))
    h_obj,h_qid=defaultdict(list),defaultdict(list)
    for row in head_rows:
        obj=quote18(txt(row["Salesforce Record ID"]))
        qid=txt(row["AMEA Quotation ID"])
        if obj:h_obj[obj].append(row)
        if re.fullmatch(FORMATS["QID"],qid):h_qid[qid].append(row)
    details=defaultdict(list)
    for row in detail_rows:
        details[txt(row["SFDC Quotation ID"])].append(day(row["Created Date"]))

    # Keep parity's exact raw-ID/week denominator. An alias or cross-week
    # collision is held instead of silently merging or counting it twice.
    groups=defaultdict(list)
    aliases=defaultdict(set)
    for row in approvals[1:]:
        start=parity.WEEK_STATUS.fullmatch(txt(row[5])).group(1)
        raw=txt(row[3])
        groups[(start,raw)].append(row)
        obj=quote18(raw)
        if obj:aliases[obj].add((start,raw))
    if len(groups)!=coverage["immutable_approval_sum"]:
        fail("CREATION_APPROVAL_DENOMINATOR")

    by_week=defaultdict(Counter)
    states=Counter()
    date_reasons=Counter()
    primary_date_reasons=Counter()
    for (start,raw),rows in groups.items():
        first=dt.date.fromisoformat(start)
        last=first+dt.timedelta(days=6)
        obj=quote18(raw)
        dates=[day(row[0],approval=True) for row in rows]
        if not obj:
            state="ID_FORMAT_REVIEW"
        elif len(aliases[obj])!=1:
            state="ID_ALIAS_OR_WEEK_CONFLICT"
        elif any(d is None or not first<=d<=last for d in dates):
            state="APPROVAL_DATE_REVIEW"
            reasons={approval_date_reason(row[0],first,last) for row in rows}-{""}
            if not reasons or reasons-set(APPROVAL_DATE_REASONS):
                fail("CREATION_DATE_REASON_PARTITION")
            date_reasons.update(reasons)
            primary_date_reasons[next(k for k in APPROVAL_DATE_REASONS if k in reasons)]+=1
        elif not h_obj[obj]:
            state="HEADER_ID_MISSING"
        elif len(h_obj[obj])!=1:
            state="HEADER_ID_OR_QID_AMBIGUOUS"
        else:
            header=h_obj[obj][0]
            qid=txt(header["AMEA Quotation ID"])
            # The report header uses a historically mislabeled QID column.
            # No join from AMEA project ID, name, or QID-embedded date.
            if len(h_qid[qid])!=1 or h_qid[qid][0] is not header:
                state="HEADER_ID_OR_QID_AMBIGUOUS"
            elif any(txt(r[i]).startswith("QID-") and txt(r[i])!=qid
                     for r in rows for i in (1,2)):
                state="APPROVAL_QID_CONFLICT"
            elif not details[qid]:
                state="DETAIL_ROWS_MISSING"
            elif None in details[qid]:
                state="DETAIL_DATE_MISSING_OR_INVALID"
            elif len(set(details[qid]))!=1:
                state="DETAIL_DATE_CONFLICT"
            else:
                created=details[qid][0]
                if created>min(dates) or created>receipt:
                    state="CREATED_AFTER_APPROVAL_OR_RECEIPT"
                elif first<=created<=last:
                    state="SAME_WEEK_REPORT_DATE"
                else:
                    state="EARLIER_WEEK_REPORT_DATE"
        states[state]+=1
        by_week[start][state]+=1
    if sum(states.values())!=len(groups):
        fail("CREATION_ID_PARTITION")
    if (sum(primary_date_reasons.values())!=states["APPROVAL_DATE_REVIEW"]
            or any(primary_date_reasons[k]>date_reasons[k] or
                   date_reasons[k]>states["APPROVAL_DATE_REVIEW"] for k in APPROVAL_DATE_REASONS)):
        fail("CREATION_DATE_REASON_PARTITION")

    week_rows={txt(r[0]):r for r in weekly[1:] if r and txt(r[0])}
    weeks=Counter()
    mismatch_weeks=[]
    matched_approved=matched_same_week=0
    for w in coverage["weeks"]:
        key=w["week_start"]
        counter=by_week[key]
        n=w["observed_immutable_approval_ids"]
        if sum(counter.values())!=n:fail("CREATION_WEEK_PARTITION")
        same=counter["SAME_WEEK_REPORT_DATE"]
        known=sum(counter[k] for k in KNOWN)
        raw_h=txt(week_rows[key][7] if len(week_rows[key])>7 else "")
        if not n:
            status="NO_APPROVAL_EVIDENCE"
        elif known!=n:
            status="DETAIL_COVERAGE_INCOMPLETE"
        elif not raw_h:
            status="H_SOURCE_MISSING"
        elif not parity.COUNT.fullmatch(raw_h) or int(raw_h)!=same:
            status="H_SOURCE_INVALID_OR_MISMATCH"
            source_h=int(raw_h) if parity.COUNT.fullmatch(raw_h) else None
            mismatch_weeks.append({"week_start":key,"week_end":w["week_end"],
                                   "approved_members":n,"report_same_week":same,
                                   "source_h":source_h,
                                   "delta_report_minus_h":same-source_h if source_h is not None else None})
        else:
            status="H_REPORT_DATE_PARITY"
            matched_approved+=n
            matched_same_week+=same
        weeks[status]+=1
    if sum(weeks.values())!=coverage["weekly_source_rows"]:
        fail("CREATION_WEEK_TOTAL")
    return {"approval_observations":len(groups),"weekly_rows":coverage["weekly_source_rows"],
            "detail_rows":len(detail_rows),"detail_qids":len(details),"header_rows":len(head_rows),
            "report_hash_verified":True,"report_receipt_timestamp_verified":True,
            "approval_states":{k:states[k] for k in ID_STATES},
            "week_states":{k:weeks[k] for k in WEEK_STATES},
            "approval_date_reasons":{k:date_reasons[k] for k in APPROVAL_DATE_REASONS},
            "approval_date_primary_reasons":{k:primary_date_reasons[k] for k in APPROVAL_DATE_REASONS},
            "complete_mismatch_weeks":mismatch_weeks,
            "full_parity_approved_members":matched_approved,
            "full_parity_same_week_members":matched_same_week,
            "report_date_semantics":"CREATED_DATE_IN_QUOTATION_DETAIL_REPORT",
            "live_sfdc_created_date_verified":False,"approval_completeness_proved":False,
            "source_writes":0,"target_writes":0,"atomic_snapshot_proved":False}


def normalize_hour_candidates(approvals):
    """Return a private copy with only valid in-week single-digit hours padded."""
    candidate=[list(row) for row in approvals]
    changed=0
    for row in candidate[1:]:
        if len(row)<6:
            continue
        match=re.fullmatch(r"(\d{4}-\d{2}-\d{2}) ([0-9]):([0-9]{2}):([0-9]{2})",txt(row[0]))
        week=parity.WEEK_STATUS.fullmatch(txt(row[5]))
        if not match or not week:
            continue
        value=f"{match[1]} 0{match[2]}:{match[3]}:{match[4]}"
        normalized=day(value,approval=True)
        if normalized is None or not dt.date.fromisoformat(week[1])<=normalized<=dt.date.fromisoformat(week[2]):
            continue
        row[0]=value
        changed+=1
    return candidate,changed


def shadow_one_digit_hour(weekly,approvals,detail,audit,headers,baseline):
    """Counterfactual only; formatted text does not attest to cell type or timezone."""
    candidate,changed=normalize_hour_candidates(approvals)
    alternative=(summarize(weekly,candidate,detail,audit,headers) if changed else baseline)
    if alternative["approval_observations"]!=baseline["approval_observations"]:
        fail("CREATION_SHADOW_DENOMINATOR_CHANGED")
    return {"normalized_rows":changed,
            "approval_states":alternative["approval_states"],
            "week_states":alternative["week_states"],
            "complete_mismatch_weeks":alternative["complete_mismatch_weeks"],
            "additional_date_covered":sum(alternative["approval_states"][k]-baseline["approval_states"][k] for k in KNOWN),
            "approval_review_reduction":baseline["approval_states"]["APPROVAL_DATE_REVIEW"]-alternative["approval_states"]["APPROVAL_DATE_REVIEW"],
            "official_counts_unchanged":True,
            "source_cell_type_attested":False,
            "live_sfdc_created_date_verified":False,
            "source_writes":0,"target_writes":0}


def explicit_qid_candidates(approvals,headers):
    """Test explicit approval QID claims without creating authoritative headers.

    Only use claims in dedicated approval columns, exact checksum-valid object
    IDs, a single raw ID/week and a single QID across all claimants. An existing
    header, even an invalid or conflicting one, cannot be overridden. Synthetic
    headers exist solely in this private counterfactual; never emit or persist
    them. The ordinary summarize gates still verify receipt, detail date,
    chronology and week counts. No Native object/QID relation is certified.
    """
    normalized,changed=normalize_hour_candidates(approvals)
    header_rows,header_cols=rowdict(headers,("AMEA Quotation ID","Salesforce Record ID"))
    ix={k:i for i,k in enumerate(header_cols)}
    existing_objects=set()
    existing_qids=set()
    for r in header_rows:
        raw=txt(r["Salesforce Record ID"])
        o=quote18(raw)
        if o:existing_objects.add(o)
        # A malformed checksum on a matching 15-character prefix is also a
        # conflict, not permission to fabricate a replacement.
        if re.fullmatch(r"a0P[A-Za-z0-9]{12}(?:[A-Za-z0-9]{3})?",raw):
            existing_objects.add(quote18(raw[:15]))
        q=txt(r["AMEA Quotation ID"])
        if q:existing_qids.add(q)
    groups=defaultdict(list)
    aliases=defaultdict(set)
    claims=defaultdict(set)
    for row in normalized[1:]:
        week=parity.WEEK_STATUS.fullmatch(txt(row[5])).group(1)
        raw=txt(row[3])
        o=quote18(raw)
        if not o:continue
        groups[(week,raw)].append(row)
        aliases[o].add((week,raw))
        for q in (txt(row[1]),txt(row[2])):
            if re.fullmatch(FORMATS["QID"],q):claims[q].add(o)
    synthetic=[]
    states=Counter()
    for (week,raw),rows in groups.items():
        o=quote18(raw)
        if o in existing_objects:continue
        first=dt.date.fromisoformat(week)
        last=first+dt.timedelta(days=6)
        dates=[day(row[0],approval=True) for row in rows]
        if len(aliases[o])!=1 or any(d is None or not first<=d<=last for d in dates):
            states["APPROVAL_ID_OR_DATE_REVIEW"]+=1
            continue
        qs={txt(row[i]) for row in rows for i in (1,2) if txt(row[i]).startswith("QID-")}
        if len(qs)!=1 or not re.fullmatch(FORMATS["QID"],next(iter(qs))):
            states["QID_MISSING_OR_AMBIGUOUS"]+=1
            continue
        q=next(iter(qs))
        if q in existing_qids or claims[q]!={o}:
            states["QID_CLAIM_CONFLICT"]+=1
            continue
        candidate=[""]*len(header_cols)
        candidate[ix["AMEA Quotation ID"]]=q
        candidate[ix["Salesforce Record ID"]]=o
        synthetic.append(candidate)
        states["EXPLICIT_QID_HEADER_CANDIDATE"]+=1
    return normalized,changed,synthetic,states


def shadow_explicit_qid(weekly,approvals,detail,audit,headers,baseline):
    # Validate source and denominator before preparing any counterfactual.
    hour=summarize(weekly,normalize_hour_candidates(approvals)[0],detail,audit,headers)
    normalized,changed,synthetic,states=explicit_qid_candidates(approvals,headers)
    alternative=summarize(weekly,normalized,detail,audit,[list(r) for r in headers]+synthetic)
    if alternative["approval_observations"]!=baseline["approval_observations"]:
        fail("CREATION_SHADOW_DENOMINATOR_CHANGED")
    return {"hour_normalized_rows":changed,
            "claim_states":dict(sorted(states.items())),
            "approval_states":alternative["approval_states"],
            "week_states":alternative["week_states"],
            "complete_mismatch_weeks":alternative["complete_mismatch_weeks"],
            "additional_date_covered_vs_hour":sum(alternative["approval_states"][k]-hour["approval_states"][k] for k in KNOWN),
            "official_counts_unchanged":True,"native_object_header_certified":False,
            "live_sfdc_created_date_verified":False,"source_writes":0,"target_writes":0}


def run(session):
    first=observe(session)
    result=summarize(*first[1])
    result["single_digit_hour_shadow"]=shadow_one_digit_hour(*first[1],result)
    result["explicit_qid_shadow"]=shadow_explicit_qid(*first[1],result)
    if first!=observe(session):
        fail("CREATION_REPEATED_SNAPSHOT_CHANGED")
    result["repeated_snapshots_equal"]=True
    return result


def verify_opportunity_receipt(source, audit, now=None):
    """Verify complete staged Opportunity payload against its unique receipt."""
    rows,headers=source
    audit_rows,audit_headers=audit
    required={"Entity","Source Received KST","Ingest Checked KST","Rows","Unique IDs",
              "Duplicate IDs","Missing IDs","Content SHA256","State","Source Kind"}
    if not required.issubset(audit_headers) or not {"Opportunity ID","Stage"}.issubset(headers):
        fail("BRIDGE_OPPORTUNITY_RECEIPT_SCHEMA")
    matches=[r for r in audit_rows if r["Entity"]=="Opportunities"]
    if len(matches)!=1:
        fail("BRIDGE_OPPORTUNITY_RECEIPT_UNIQUE")
    record=matches[0]
    if (record["Source Kind"]!="QQ IMAP" or record["State"] not in
            {"STAGED_NOT_PROMOTED","PRESERVED_NO_NEW_REPORT"}):
        fail("BRIDGE_OPPORTUNITY_RECEIPT_STATE")
    values=[[str(row.get(h,"")) for h in headers] for row in rows]
    digest=hashlib.sha256(json.dumps([headers,values],ensure_ascii=False,
                                   separators=(",",":")).encode("utf-8")).hexdigest()
    if not re.fullmatch(r"[a-f0-9]{64}",txt(record["Content SHA256"])) or digest!=record["Content SHA256"]:
        fail("BRIDGE_OPPORTUNITY_RECEIPT_HASH")
    keys=[txt(row["Opportunity ID"]) for row in rows]
    if not keys or any(not key for key in keys) or len(keys)!=len(set(keys)):
        fail("BRIDGE_OPPORTUNITY_RECEIPT_KEYS")
    expected=(len(keys),len(keys),0,0)
    counters=[txt(record[k]) for k in ("Rows","Unique IDs","Duplicate IDs","Missing IDs")]
    if any(not re.fullmatch(r"[0-9]+",v) for v in counters) or tuple(map(int,counters))!=expected:
        fail("BRIDGE_OPPORTUNITY_RECEIPT_COUNTS")
    try:
        received=dt.datetime.strptime(record["Source Received KST"],"%Y-%m-%d %H:%M:%S KST").replace(
            tzinfo=dt.timezone(dt.timedelta(hours=9)))
        checked=dt.datetime.strptime(record["Ingest Checked KST"],"%Y-%m-%d %H:%M:%S KST").replace(
            tzinfo=dt.timezone(dt.timedelta(hours=9)))
    except (TypeError,ValueError):
        fail("BRIDGE_OPPORTUNITY_RECEIPT_TIME")
    now=now or dt.datetime.now(dt.timezone.utc)
    if checked<received or max(received,checked)>now+dt.timedelta(minutes=10):
        fail("BRIDGE_OPPORTUNITY_RECEIPT_TIME")
    return received


def date_change_reason(before,after):
    """Fixed aggregate diagnostics, never certify a native timestamp."""
    if before is None:return "PREVIOUS_INVALID"
    if before==after:return "EQUAL"
    delta=(after-before).days
    if abs(delta)==1:return "PLUS_ONE_DAY" if delta>0 else "MINUS_ONE_DAY"
    if before.year==after.year and before.month==after.day and before.day==after.month:
        return "MONTH_DAY_SWAP_CANDIDATE"
    return "OTHER_FORWARD" if delta>0 else "OTHER_BACKWARD"


def qid_date_alignment(before,after,qid):
    m=re.fullmatch(r"QID-(\d{4}-\d{2}-\d{2})-[0-9]+",qid)
    if not m:return "QID_DAY_UNAVAILABLE"
    qday=day(m[1])
    if qday is None:return "QID_DAY_UNAVAILABLE"
    if qday==before and qday==after:return "BOTH_MATCH"
    if qday==before:return "PREVIOUS_ONLY"
    if qday==after:return "REPORT_ONLY"
    return "NEITHER_MATCH"


def bridge_preview(detail,audit,opportunities,verified,review,bridge,headers,*,_date_candidates=None):
    """Aggregate-only alternative to legacy first-match VLOOKUP.

    Every process line must support a group value; review records are never
    promoted. A date-only candidate is not an approved change. No row payload
    or write plan is emitted.
    """
    fields=("SFDC Quotation ID","Opportunity ID","Created Date","Active",
            "Account Name: Account Name","Contact Name: Full Name")
    raw=rowdict(detail,fields)
    audit_source=rowdict(audit,("Entity","Source Received KST","Content SHA256"))
    evidence=verify_qq_process_report_audit(raw,audit_source)
    receipt=day(evidence["received_kst"],approval=True)
    if receipt is None:
        fail("BRIDGE_RECEIPT_DATE")
    opp_source=rowdict(opportunities,("Opportunity ID","Stage"))
    verify_opportunity_receipt(opp_source,audit_source)
    opp_rows=opp_source[0]
    header_rows,_=rowdict(headers,("AMEA Quotation ID","Salesforce Record ID"))
    header_by_qid=defaultdict(list)
    header_by_object=defaultdict(list)
    for row in header_rows:
        key=txt(row["AMEA Quotation ID"])
        object_id=quote18(txt(row["Salesforce Record ID"]))
        if key:
            header_by_qid[key].append(object_id)
        if object_id:
            header_by_object[object_id].append(key)
    vr,_=rowdict(verified,("Quotation ID","Opportunity ID","Opportunity Stage",
                          "Quote Active (report only)","Quote Process Rows","Relation State"))
    rr,_=rowdict(review,("Quotation ID","Quote Process Rows","Distinct Opportunity IDs",
                         "Opportunity ID Missing Rows","Opportunity IDs Not In Export","Reason","Review State"))
    br,_=rowdict(bridge,("Quotation ID","Opportunity ID","SFDC Stage","Quote Active",
                         "Account","Customer Contact","Quote Created","Match QC"))
    def index(rows,key):
        out={}
        for row in rows:
            k=txt(row[key])
            if not k or k in out:
                fail("BRIDGE_KEY_EMPTY_OR_DUPLICATE")
            out[k]=row
        return out
    opp=index(opp_rows,"Opportunity ID")
    v=index(vr,"Quotation ID")
    r=index(rr,"Quotation ID")
    old=index(br,"Quotation ID")
    groups=defaultdict(list)
    for row in raw[0]:
        q=txt(row["SFDC Quotation ID"])
        if not re.fullmatch(FORMATS["QID"],q):
            fail("BRIDGE_QID_FORMAT")
        groups[q].append(row)
    if set(v)&set(r) or set(v)|set(r)!=set(groups):
        fail("BRIDGE_RELATION_PARTITION")
    if set(old)-set(groups):
        fail("BRIDGE_OLD_ONLY_REVIEW")
    def active(value):
        return {"TRUE":"1","FALSE":"0","1":"1","0":"0"}.get(txt(value).upper())
    def one(values):
        found=set(values)
        return next(iter(found)) if len(found)==1 and None not in found and "" not in found else None
    def count_eq(value,n):
        return re.fullmatch(r"[0-9]+",txt(value)) is not None and int(txt(value))==n
    populations=Counter()
    ambiguity=Counter()
    drift=Counter()
    date_action=Counter()
    eligible=Counter()
    header_states=Counter()
    date_moves=Counter()
    date_reasons=Counter()
    qid_alignment=Counter()
    for q,rows in groups.items():
        ids={txt(x["Opportunity ID"]) for x in rows}-{""}
        missing=sum(not txt(x["Opportunity ID"]) for x in rows)
        outside=len(ids-set(opp))
        reasons=[]
        if missing:reasons.append("MISSING_OPPORTUNITY_ID")
        if outside:reasons.append("OPPORTUNITY_NOT_IN_EXPORT")
        if len(ids)!=1:reasons.append("MULTIPLE_OR_ZERO_OPPORTUNITY_IDS")
        is_verified=not reasons
        label="VERIFIED" if is_verified else "REVIEW"
        f={"Opportunity ID":one(txt(x["Opportunity ID"]) for x in rows),
           "Account":one(txt(x["Account Name: Account Name"]) for x in rows),
           "Customer Contact":one(txt(x["Contact Name: Full Name"]) for x in rows),
           "Quote Active":one(active(x["Active"]) for x in rows),
           "Quote Created":one(day(x["Created Date"]) for x in rows)}
        if f["Quote Created"] is not None and f["Quote Created"]>receipt:
            f["Quote Created"]=None
        f["SFDC Stage"]=txt(opp[f["Opportunity ID"]]["Stage"]) or None if is_verified else None
        if is_verified:
            if q not in v:
                fail("BRIDGE_VERIFIED_CLASSIFICATION_MISMATCH")
            row=v[q]
            if (txt(row["Opportunity ID"])!=f["Opportunity ID"]
                    or txt(row["Opportunity Stage"])!=f["SFDC Stage"]
                    or active(row["Quote Active (report only)"])!=f["Quote Active"]
                    or not count_eq(row["Quote Process Rows"],len(rows))
                    or txt(row["Relation State"])!="QUOTE_OPPORTUNITY_ID_VERIFIED_NOT_REVENUE"):
                fail("BRIDGE_VERIFIED_VALUE_MISMATCH")
        else:
            if q not in r:
                fail("BRIDGE_REVIEW_CLASSIFICATION_MISMATCH")
            row=r[q]
            if (txt(row["Reason"])!=" | ".join(reasons) or txt(row["Review State"])!="NEEDS_REVIEW"
                    or not count_eq(row["Quote Process Rows"],len(rows))
                    or not count_eq(row["Distinct Opportunity IDs"],len(ids))
                    or not count_eq(row["Opportunity ID Missing Rows"],missing)
                    or not count_eq(row["Opportunity IDs Not In Export"],outside)):
                fail("BRIDGE_REVIEW_VALUE_MISMATCH")
        for key,value in f.items():
            if value is None:
                ambiguity[label+":"+key]+=1
        previous=old.get(q)
        population=("EXISTING_" if previous else "MISSING_")+label
        populations[population]+=1
        matches=header_by_qid[q]
        header_exact=(len(matches)==1 and bool(matches[0])
                      and header_by_object[matches[0]]==[q])
        header_states[population+(":EXACT_OBJECT_HEADER" if header_exact else ":HEADER_REVIEW")]+=1
        if previous is None:
            if is_verified and all(x is not None for x in f.values()):
                eligible["MISSING_VERIFIED_ALL_FIELDS_READY" if header_exact
                         else "MISSING_VERIFIED_HEADER_REVIEW"]+=1
            else:
                eligible["MISSING_HOLD"]+=1
            continue
        if not is_verified:
            if txt(previous["Match QC"])=="LINKED":
                fail("BRIDGE_REVIEW_PREVIOUSLY_LINKED")
        elif txt(previous["Match QC"])!="LINKED":
            fail("BRIDGE_VERIFIED_PREVIOUSLY_UNLINKED")
        changes=[]
        for key,value in f.items():
            if value is None:
                continue
            before=(day(previous[key]) if key=="Quote Created" else
                    active(previous[key]) if key=="Quote Active" else txt(previous[key]))
            if before!=value:
                drift[label+":"+key]+=1
                changes.append(key)
        date_action[label+("_DATE_UNVERIFIED" if f["Quote Created"] is None else
                          "_DATE_CHANGE" if "Quote Created" in changes else "_DATE_EQUAL")]+=1
        if "Quote Created" in changes:
            before=day(previous["Quote Created"])
            after=f["Quote Created"]
            date_reasons[label+":"+date_change_reason(before,after)]+=1
            qid_alignment[label+":"+qid_date_alignment(before,after,q)]+=1
            if before is None:
                date_moves["INVALID_OR_BLANK_PREVIOUS_DATE"]+=1
            else:
                def friday(d):
                    return d-dt.timedelta(days=(d.weekday()-4)%7)
                date_moves["DATE_CHANGED"]+=1
                if friday(before)!=friday(after):
                    date_moves["WEEK_CHANGED"]+=1
                if (before.year,before.month)!=(after.year,after.month):
                    date_moves["MONTH_CHANGED"]+=1
                if before.year!=after.year:
                    date_moves["YEAR_CHANGED"]+=1
        if is_verified and header_exact and changes==["Quote Created"] and all(x is not None for x in f.values()):
            eligible["EXISTING_VERIFIED_DATE_ONLY"]+=1
            if (_date_candidates is not None and date_change_reason(before,after)=="MONTH_DAY_SWAP_CANDIDATE"
                    and qid_date_alignment(before,after,q)=="REPORT_ONLY"):
                _date_candidates[q]=(matches[0],after.isoformat())
        elif changes or not header_exact or any(x is None for x in f.values()):
            eligible["EXISTING_OTHER_REVIEW"]+=1
        else:
            eligible["EXISTING_UNCHANGED"]+=1
    if sum(populations.values())!=len(groups) or sum(eligible.values())!=len(groups):
        fail("BRIDGE_PREVIEW_PARTITION")
    return {"quote_ids":len(groups),"process_rows":len(raw[0]),"bridge_ids":len(old),
            "populations":dict(sorted(populations.items())),
            "field_ambiguity":dict(sorted(ambiguity.items())),
            "field_drift":dict(sorted(drift.items())),
            "date_actions":dict(sorted(date_action.items())),
            "candidate_classes":dict(sorted(eligible.items())),
            "native_object_header_states":dict(sorted(header_states.items())),
            "date_period_changes":dict(sorted(date_moves.items())),
            "date_change_reasons":dict(sorted(date_reasons.items())),
            "date_qid_alignment":dict(sorted(qid_alignment.items())),
            "quote_receipt_hash_verified":True,"opportunity_receipt_hash_verified":True,
            "native_sfdc_verified":False,"apply_authorized":False,
            "source_writes":0,"target_writes":0}


def verify_bridge_date_only_readback(before,after,native_rows,expected_count):
    """Pure acceptance gate: not a writer, no native-source authentication.
    Native rows must be acquired independently by an authorized operator.
    Exact value snapshots do not establish formula preservation or permissions.
    """
    if type(expected_count) is not int or expected_count<=0 or len(before)!=7 or len(after)!=7:
        fail("BRIDGE_REPAIR_SCOPE")
    candidates={}
    bridge_preview(*before,_date_candidates=candidates)
    if len(candidates)!=expected_count:
        fail("BRIDGE_REPAIR_CANDIDATE_COUNT")
    if any(before[i]!=after[i] for i in range(7) if i!=5):
        fail("BRIDGE_REPAIR_REFERENCE_CHANGED")
    native,_=rowdict(native_rows,("Quotation ID","Salesforce Record ID","CreatedDate UTC"))
    observed={}
    for row in native:
        q=txt(row["Quotation ID"])
        if q not in candidates or q in observed:fail("BRIDGE_REPAIR_NATIVE_SCOPE")
        oid,wanted=candidates[q]
        stamp=txt(row["CreatedDate UTC"])
        if (quote18(txt(row["Salesforce Record ID"]))!=oid or
                not re.fullmatch(r"2026-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z",stamp)):
            fail("BRIDGE_REPAIR_NATIVE_ID_OR_TIME")
        try:utc=dt.datetime.fromisoformat(stamp.replace("Z","+00:00"))
        except ValueError:fail("BRIDGE_REPAIR_NATIVE_ID_OR_TIME")
        if (utc+dt.timedelta(hours=9)).date().isoformat()!=wanted:
            fail("BRIDGE_REPAIR_NATIVE_KST_MISMATCH")
        observed[q]=wanted
    if set(observed)!=set(candidates):fail("BRIDGE_REPAIR_NATIVE_INCOMPLETE")
    b,a=before[5],after[5]
    if not b or not a or b[0]!=a[0] or len(b)!=len(a):
        fail("BRIDGE_REPAIR_ROW_SHAPE")
    cols=b[0]
    if cols.count("Quotation ID")!=1 or cols.count("Quote Created")!=1:
        fail("BRIDGE_REPAIR_SCHEMA")
    qi,di=cols.index("Quotation ID"),cols.index("Quote Created")
    changed=set()
    for old,new in zip(b[1:],a[1:]):
        if old==new:continue
        if len(old)!=len(new) or len(old)<=max(qi,di):
            fail("BRIDGE_REPAIR_ROW_SHAPE")
        q=txt(old[qi])
        if q not in candidates or q in changed:
            fail("BRIDGE_REPAIR_OUTSIDE_SCOPE")
        if old[:di]+old[di+1:]!=new[:di]+new[di+1:]:
            fail("BRIDGE_REPAIR_NONDATE_CHANGED")
        if new[di]!=observed[q]:fail("BRIDGE_REPAIR_WRONG_DATE")
        changed.add(q)
    if changed!=set(candidates):fail("BRIDGE_REPAIR_INCOMPLETE")
    bridge_preview(*after)
    return {"status":"VALUE_SNAPSHOT_DATE_ONLY_PASS","changed_dates":len(changed),
            "bridge_rows_preserved":len(b)-1,"native_input_date_parity":True,
            "native_source_authenticated":False,"formula_preservation_verified":False,
            "apply_authorized":False,"source_writes":0,"target_writes":0}


def compare_css_creation_sources(weekly,approvals,detail,audit,headers,legacy,auto):
    """Compare original weekly-writer date evidence to receipt-bound detail.

    This counterfactual never declares either source authoritative for Native
    CreatedDate. Preserve the exact raw-ID join used by the current writer.
    Require a complete report-side shadow denominator before interpreting H.
    No source IDs, date pairs, or proposed write payload are returned.
    """
    baseline=summarize(weekly,approvals,detail,audit,headers)
    normalized,_,synthetic,_=explicit_qid_candidates(approvals,headers)
    combined=[list(r) for r in headers]+synthetic
    alternative=summarize(weekly,normalized,detail,audit,combined)
    n=baseline["approval_observations"]
    if sum(alternative["approval_states"][k] for k in KNOWN)!=n:
        fail("CREATION_CSS_COMPARISON_DETAIL_INCOMPLETE")
    source_dates=defaultdict(set)
    for table,is_auto in ((legacy,False),(auto,True)):
        required=["salesforce_record_id","quotation_created_date"]
        if is_auto:required.append("approval_evidence")
        rows,_=rowdict(table,required)
        for row in rows:
            if is_auto and txt(row["approval_evidence"]) not in (
                    "APPROVED_TEXT","EXISTS_IN_LEGACY","VERIFIED_LEGACY_RECORD"):
                continue
            raw=txt(row["salesforce_record_id"])
            # Do not treat an invalid date as a usable value.
            value=day(row["quotation_created_date"])
            if raw and value is not None:
                source_dates[raw].add(value)
    details=defaultdict(set)
    for row in rowdict(detail,("SFDC Quotation ID","Created Date"))[0]:
        details[txt(row["SFDC Quotation ID"])].add(day(row["Created Date"]))
    qids={}
    for row in rowdict(combined,("AMEA Quotation ID","Salesforce Record ID"))[0]:
        qids[quote18(txt(row["Salesforce Record ID"]))]=txt(row["AMEA Quotation ID"])
    synthetic_ids={quote18(txt(row["Salesforce Record ID"])) for row in
                   rowdict([headers[0]]+synthetic,("AMEA Quotation ID","Salesforce Record ID"))[0]}
    groups={(txt(row[5])[:10],txt(row[3])) for row in normalized[1:]}
    if len(groups)!=n:fail("CREATION_CSS_COMPARISON_DENOMINATOR")
    states=Counter()
    by_week=defaultdict(Counter)
    offsets=Counter()
    cohorts=Counter()
    for start,raw in groups:
        first=dt.date.fromisoformat(start)
        last=first+dt.timedelta(days=6)
        o=quote18(raw)
        report=next(iter(details[qids[o]]))
        css=source_dates[raw]
        c=by_week[start]
        c["n"]+=1
        if len(css)!=1:
            state="CSS_DATE_MISSING" if not css else "CSS_DATE_CONFLICT"
        else:
            before=next(iter(css))
            if before>last:
                state="CSS_DATE_AFTER_WEEK"
            else:
                state="DATE_EQUAL" if before==report else "DATE_DIFFERENT"
                c["complete"]+=1
                css_same=first<=before<=last
                report_same=first<=report<=last
                c["css_same"]+=css_same
                c["report_same"]+=report_same
                if before!=report:
                    offsets["PLUS_ONE_DAY" if report-before==dt.timedelta(days=1) else
                            "MINUS_ONE_DAY" if before-report==dt.timedelta(days=1) else "OTHER"]+=1
                    c["date_diff"]+=1
                    c["membership_diff"]+=css_same!=report_same
        states[state]+=1
        cohorts[("EXPLICIT_QID_SHADOW:" if o in synthetic_ids else "HEADER:")+state]+=1
    week_states=Counter()
    changes=[]
    week_rows={txt(r[0]):r for r in weekly[1:] if r and txt(r[0])}
    for start,c in sorted(by_week.items()):
        if c["n"]!=c["complete"]:
            week_states["CSS_INCOMPLETE"]+=1
            continue
        h=txt(week_rows[start][7] if len(week_rows[start])>7 else "")
        if not parity.COUNT.fullmatch(h):
            week_states["H_UNAVAILABLE"]+=1
        else:
            week_states["CSS_H_PARITY" if int(h)==c["css_same"] else "CSS_H_MISMATCH"]+=1
            week_states["REPORT_H_PARITY" if int(h)==c["report_same"] else "REPORT_H_MISMATCH"]+=1
        if c["date_diff"]:
            week_states["DATE_CONFLICT_NET_ZERO" if c["css_same"]==c["report_same"] else "DATE_CONFLICT_NET_CHANGE"]+=1
        if c["css_same"]!=c["report_same"]:
            changes.append({"week_start":start,"members":c["n"],"css_same_week":c["css_same"],
                            "report_same_week":c["report_same"],"membership_differences":c["membership_diff"]})
    return {"approval_observations":n,"source_date_states":dict(sorted(states.items())),
            "comparison_cohorts":dict(sorted(cohorts.items())),
            "difference_directions":dict(sorted(offsets.items())),
            "week_states":dict(sorted(week_states.items())),
            "individual_membership_differences":sum(c["membership_diff"] for c in by_week.values()),
            "net_change_weeks":changes,"native_created_date_verified":False,
            "timezone_cause_certified":False,"official_counts_unchanged":True,
            "source_writes":0,"target_writes":0}


def run_css_creation_preview(session):
    first=observe(session)
    css=observe(session,CSS_DATE_SPECS,CSS_BOOK)
    result=compare_css_creation_sources(*first[1],*css[1])
    if first!=observe(session) or css!=observe(session,CSS_DATE_SPECS,CSS_BOOK):
        fail("CREATION_CSS_COMPARISON_SNAPSHOT_CHANGED")
    result["repeated_snapshots_equal"]=True
    return result


def run_bridge_preview(session):
    first=observe(session,BRIDGE_SPECS)
    result=bridge_preview(*first[1])
    if first!=observe(session,BRIDGE_SPECS):
        fail("BRIDGE_REPEATED_SNAPSHOT_CHANGED")
    result["repeated_snapshots_equal"]=True
    return result


def main():
    creds=parity.service_account.Credentials.from_service_account_info(
        json.loads(os.environ["GCP_SERVICE_ACCOUNT_JSON"]),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
    session=parity.AuthorizedSession(creds)
    if sys.argv[1:]==["--css-creation-preview"]:
        print("QUOTE_CREATED_CSS_COMPARISON_V1 "+json.dumps(run_css_creation_preview(session),sort_keys=True),flush=True)
        return
    if sys.argv[1:]==["--bridge-preview"]:
        print("QUOTE_BRIDGE_PREVIEW_V1 "+json.dumps(run_bridge_preview(session),sort_keys=True),flush=True)
        return
    if sys.argv[1:]:
        fail("CREATION_UNSUPPORTED_ARGUMENT")
    result=run(session)
    fixed=(("approval_observations",result["approval_observations"]),
           ("weekly_rows",result["weekly_rows"]),("detail_rows",result["detail_rows"]),
           ("detail_qids",result["detail_qids"]),("header_rows",result["header_rows"]))
    print("QUOTE_CREATED_DETAIL_POPULATION_V1 "+" ".join(f"{k}={v}" for k,v in fixed)
          +" report_hash_verified=true repeated_snapshots_equal=true source_writes=0 target_writes=0",flush=True)
    for tag,key in (("QUOTE_CREATED_DETAIL_ID_STATES_V1","approval_states"),
                    ("QUOTE_CREATED_DETAIL_WEEK_STATES_V1","week_states")):
        print(tag+" "+" ".join(f"{k}={v}" for k,v in result[key].items()),flush=True)
    print("QUOTE_CREATED_DETAIL_MATCH_V1 full_parity_approved_members="
          +str(result["full_parity_approved_members"])+" full_parity_same_week_members="
          +str(result["full_parity_same_week_members"])
          +" live_sfdc_created_date_verified=false approval_completeness_proved=false",flush=True)
    for tag,key in (("QUOTE_CREATED_DETAIL_APPROVAL_DATE_REASONS_V1","approval_date_reasons"),
                    ("QUOTE_CREATED_DETAIL_APPROVAL_DATE_PRIMARY_V1","approval_date_primary_reasons")):
        print(tag+" "+" ".join(f"{k}={v}" for k,v in result[key].items()),flush=True)
    shadow=result["single_digit_hour_shadow"]
    print("QUOTE_CREATED_HOUR_SHADOW_V1 normalized_rows="+str(shadow["normalized_rows"])
          +" additional_date_covered="+str(shadow["additional_date_covered"])
          +" approval_review_reduction="+str(shadow["approval_review_reduction"])
          +" official_counts_unchanged=true source_cell_type_attested=false"
          +" source_writes=0 target_writes=0",flush=True)
    for tag,key in (("QUOTE_CREATED_HOUR_SHADOW_ID_STATES_V1","approval_states"),
                    ("QUOTE_CREATED_HOUR_SHADOW_WEEK_STATES_V1","week_states")):
        print(tag+" "+" ".join(f"{k}={v}" for k,v in shadow[key].items()),flush=True)
    qid_shadow=result["explicit_qid_shadow"]
    print("QUOTE_CREATED_QID_SHADOW_V1 "+json.dumps(qid_shadow,sort_keys=True),flush=True)
    # Bounded individual aggregate lines. No customer identifiers, raw dates
    # outside known week boundaries or source record values in logs.
    mismatches=result["complete_mismatch_weeks"]
    if len(mismatches)!=result["week_states"]["H_SOURCE_INVALID_OR_MISMATCH"]:
        fail("CREATION_MISMATCH_PARTITION")
    for row in mismatches[:100]:
        print("QUOTE_CREATED_DETAIL_MISMATCH_WEEK_V1 "+" ".join(
            f"{k}={v if v is not None else 'INVALID'}" for k,v in row.items()),flush=True)
    if len(mismatches)>100:
        print("QUOTE_CREATED_DETAIL_MISMATCH_TRUNCATED_V1 omitted="+str(len(mismatches)-100),flush=True)
    if mismatches:
        fail("CREATION_COMPLETE_WEEK_H_MISMATCH")


if __name__=="__main__":
    try:main()
    except Exception as exc:
        reason=txt(exc)
        if not (isinstance(exc,(CreationAuditError,ReportSourceError)) and re.fullmatch(r"[A-Z0-9_]{5,100}",reason)):
            reason="CREATION_AUDIT_UNAVAILABLE"
        print("QUOTE_CREATED_DETAIL_HOLD_V1 code="+reason+" type="+type(exc).__name__
              +" source_writes=0 target_writes=0",file=sys.stderr,flush=True)
        sys.exit(2)
