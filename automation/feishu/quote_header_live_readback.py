#!/usr/bin/env python3
"""Read-only acceptance: latest approval, fourth report, review grid and chart.

Never publish quote identifiers, descriptions, prices, customer information or
credentials. A live metadata readback is not proof of browser popup rendering.
"""
from collections import Counter
import datetime as dt
import os
import re
import sys

import quote_process_amount as q
import weekly_quote_review as w
import weekly_quote_live_chart as live
import weekly_quote_review_layout as layout
import sales_metrics_sync as m
from approval_mail_weekly_bridge import supplement
from qq_mail_ingest import SafeError, auth, list_all, get_fields
from sales_native_home import table_map, target_path
from setup_sales_web import list_views
from sort_sales_home import run_cli
from shortcut_chart_dashboards import (CHARTS, BASE, cli, find_named,
    blocks_by_name, read_quote_combo, quote_config_patch)

def load_sources():
    session=m.sheets_session()
    source={}
    for book,tab,limit in (
        (m.UNIFIED_SHEET,"SFDC Email Ingest Audit",30),
        (m.UNIFIED_SHEET,"SFDC Email Quotation Raw",4500),
        (m.UNIFIED_SHEET,"SFDC Email Opportunities Raw",950),
        (m.UNIFIED_SHEET,"Quote Approval Dedup",1600),
        (m.CSS_SHEET,"Quotation Approval Auto",1000),
    ):
        source[tab]=m.req_sheet(session,book,tab,limit)
    audit=[r for r in source["SFDC Email Ingest Audit"] if q.cell(r,"Entity")==q.HEADER_ENTITY]
    if len(audit)==1 and q.cell(audit[0],"State") in q.APPROVED_SOURCE_STATES:
        source[q.HEADER_TAB]=m.req_sheet(session,m.UNIFIED_SHEET,q.HEADER_TAB,3000)
    source.update(m.load_quote_header_upload(session))
    return source,session

def snapshot(records):
    result={}
    for item in records:
        fields=item.get("fields") or {}
        key=live.plain(fields.get("Source Key"))
        if not re.fullmatch(r"QUOTE_REVIEW:a0P[A-Za-z0-9]{12}",key) or key in result:
            raise SafeError("QUOTE_HEADER_READBACK_KEY_INVALID")
        result[key]=fields
    return result

def compare(source,records,now):
    effective,stats=supplement(source,now)
    latest,old=q.latest_approval_partition(effective,require_amea=True)
    headers,state=q.verified_quote_headers(source,now)
    expected={}; counters=Counter(); issues=Counter()
    actual=snapshot(records)
    for rows,version in ((latest,w.LATEST),(old,w.SUPERSEDED)):
        for row in rows:
            key="QUOTE_REVIEW:"+q.sf15(q.cell(row,"SFDC Record ID"))
            expected[key]=version
            fields=actual.get(key)
            if fields is None:
                issues["MISSING_RECORD"]+=1
                continue
            if (live.plain(fields.get(w.VERSION_FIELD))!=version or
                live.plain(fields.get(w.AMEA_FIELD))!=q.approval_amea(row) or
                q.quote_id(live.plain(fields.get("Quote Name")))!=q.quote_id(q.cell(row,"Quotation Name")) or
                q.approval_stamp(live.plain(fields.get("Approval KST")))!=q.approval_stamp(q.cell(row,"Approval KST")) or
                live.plain(fields.get("Week Start"))!=q.week_for(q.cell(row,"Approval KST"))):
                issues["APPROVAL_VERSION_MISMATCH"]+=1
            if version==w.SUPERSEDED:
                try:
                    live.audit_stack_fields(fields)
                    if live.plain(fields.get(w.VERSION_FIELD))!=w.SUPERSEDED:
                        issues["SUPERSEDED_NOT_ISOLATED"]+=1
                except SafeError:
                    issues["SUPERSEDED_NOT_ISOLATED"]+=1
                continue
            header,match=q.header_match(headers,row)
            counters[match]+=1
            if not header:
                if live.plain(fields.get(w.REPORT_NAME_FIELD)):
                    issues["UNVERIFIED_NAME_PRESENT"]+=1
                continue
            counters["MATCHED_ACTIVE" if header["active"]=="1" else "MATCHED_INACTIVE"]+=1
            if live.plain(fields.get(w.REPORT_NAME_FIELD))!=header["name"]:
                issues["QUOTATION_NAME_MISMATCH"]+=1
            if (live.plain(fields.get("SFDC IsActive"))!=header["active"] or
                live.plain(fields.get("Quote Status"))!=("ACTIVE" if header["active"]=="1" else "INACTIVE")):
                issues["ACTIVE_MISMATCH"]+=1
            price=w.quote_k_usd(header["amount_usd"]) if header["active"]=="1" else None
            observed=live.dec(fields.get(live.AMOUNT_FIELD))
            expected_price=q.D(str(price)) if price is not None else None
            if observed!=expected_price or (price is not None and live.plain(fields.get("금액 근거"))!=header["amount_evidence"]):
                issues["DISCOUNTED_AMOUNT_MISMATCH"]+=1
            if price is not None and price==0:
                counters["MATCHED_ACTIVE_ZERO_USD"]+=1
    for key in set(actual)-set(expected):
        fields=actual[key]
        if (live.plain(fields.get(w.VERSION_FIELD))!=w.SUPERSEDED or
            live.plain(fields.get("Chart Window"))!=w.SUPERSEDED):
            issues["UNEXPLAINED_LIVE_EXTRA"]+=1
        else:
            try:live.audit_stack_fields(fields)
            except SafeError:issues["SUPERSEDED_NOT_ISOLATED"]+=1
    return {"latest":len(latest),"superseded":len(old),"source_rows":len(effective),
            "sink_rows":len(actual),"header_rows":len(headers["sid"]) if headers else 0,
            "header_state":state,"header_origin":headers["origin"] if headers else "UNAVAILABLE","matches":dict(counters),"issues":dict(issues)}

def verify_metadata(token,root,tid):
    fields=get_fields(token,target_path(root,tid))
    by_name={r.get("field_name"):r.get("type") for r in fields}
    if by_name.get(w.REPORT_NAME_FIELD)!=1 or by_name.get(w.AMEA_FIELD)!=1 or by_name.get("Quote Name")!=1 or by_name.get(w.CHECKBOX)!=7:
        raise SafeError("QUOTE_HEADER_READBACK_SCHEMA_NOT_READY")
    by_id={r.get("field_id"):r.get("field_name") for r in fields}
    views=list_views(token,target_path(root,tid))
    count=0
    for name,_,_ in w.VIEW_SPECS:
        if name not in views:
            raise SafeError("QUOTE_HEADER_READBACK_VIEW_MISSING")
        actual=run_cli("+view-get-visible-fields",BASE,tid,views[name])
        if not layout.match_columns(actual,by_id):
            raise SafeError("QUOTE_HEADER_READBACK_VIEW_COLUMNS_MISMATCH")
        count+=1
    return count

def verify_chart():
    weekly=next(x for x in CHARTS if x[0]=="WEEKLY_TREND")
    dashboard_id=find_named(cli("+dashboard-list","--base-token",BASE),weekly[2])
    if not dashboard_id or not dashboard_id.startswith("blk"):
        raise SafeError("QUOTE_HEADER_READBACK_DASHBOARD_MISSING")
    blocks=blocks_by_name(cli("+dashboard-block-list","--base-token",BASE,"--dashboard-id",dashboard_id))
    block=blocks.get(weekly[3],{})
    block_id=block.get("block_id") or block.get("id")
    if not block_id:
        raise SafeError("QUOTE_HEADER_READBACK_CHART_MISSING")
    config=read_quote_combo(dashboard_id,block_id,weekly[3])
    if quote_config_patch(config,live.config()):
        raise SafeError("QUOTE_HEADER_READBACK_CHART_CONFIG_MISMATCH")

def main():
    if os.environ.get("FEISHU_BASE_APP_TOKEN")!=BASE:
        raise SafeError("QUOTE_HEADER_READBACK_WRONG_BASE")
    source,session=load_sources()
    now=dt.datetime.now(q.KST)
    token,root=auth()
    tid=table_map(token,root).get(w.TABLE)
    if not tid:
        raise SafeError("QUOTE_HEADER_READBACK_TABLE_MISSING")
    path=target_path(root,tid)
    records=list_all(path+"/records",token,"quote_header_independent_readback")
    result=compare(source,records,now)
    print("QUOTE_HEADER_SOURCE latest="+str(result["latest"])+" superseded="+str(result["superseded"])+" source_rows="+str(result["source_rows"])+" sink_rows="+str(result["sink_rows"])+" header_rows="+str(result["header_rows"])+" state="+result["header_state"]+" origin="+result["header_origin"],flush=True)
    for name,count in sorted(result["matches"].items()):
        print("QUOTE_HEADER_MATCH_"+name+"="+str(count),flush=True)
    for name,count in sorted(result["issues"].items()):
        print("QUOTE_HEADER_ISSUE_"+name+"="+str(count),flush=True)
    views=verify_metadata(token,root,tid)
    print("QUOTE_HEADER_VIEW_COLUMNS_PASS views="+str(views),flush=True)
    verify_chart()
    print("QUOTE_HEADER_NATIVE_CHART_CONFIG_PASS source=Weekly_Quote_Review browser_popup_verified=0",flush=True)
    # Reject moving source snapshots rather than reporting false parity.
    for book,tab,limit in ((m.UNIFIED_SHEET,"SFDC Email Ingest Audit",30),
                          (m.UNIFIED_SHEET,"Quote Approval Dedup",1600),
                          (m.CSS_SHEET,"Quotation Approval Auto",1000)):
        if m.req_sheet(session,book,tab,limit)!=source[tab]:
            raise SafeError("QUOTE_HEADER_READBACK_SOURCE_CHANGED")
    if m.load_quote_header_upload(session)!={k:source[k] for k in (q.HEADER_UPLOAD_TAB,q.HEADER_UPLOAD_AUDIT) if k in source}:
        raise SafeError("QUOTE_HEADER_READBACK_SOURCE_CHANGED")
    if result["issues"] or result["header_state"]!="HEADER_VERIFIED":
        raise SafeError("QUOTE_HEADER_READBACK_PARITY_HOLD")
    print("QUOTE_HEADER_READBACK_PASS views="+str(views)+" source_writes=0 record_writes=0 browser_popup_verified=0",flush=True)

if __name__=="__main__":
    try:main()
    except Exception as exc:
        reason=str(exc)
        print("QUOTE_HEADER_READBACK_HOLD="+(reason if re.fullmatch(r"QUOTE_HEADER_READBACK_[A-Z_]+",reason) else type(exc).__name__),flush=True)
        sys.exit(1)
