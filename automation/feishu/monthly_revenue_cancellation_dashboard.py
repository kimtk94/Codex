#!/usr/bin/env python3
"""Native management-only chart; no Base record or other dashboard writes."""
import json
import os
from native_dashboard_cli import BASE, cli, collect, find_named
from monthly_revenue_cancellation_sync import TABLE, SOURCE, FIELDS, project, index_target

TITLE="Novogene · 월별 Revenue 취소 조정"
NOTE="관리용 취소 조정 기준"
COMPARE="월별 발행·취소·조정 Revenue (KRW · VAT 제외)"
CANDIDATES="월별 취소 후보 금액 (KRW · VAT 제외)"
MONTH={"field_name":"Month","mode":"integrated","sort":{"type":"group","order":"asc"}}
AMOUNTS=("Issued Net Revenue KRW","Cancellation Net Revenue KRW","Adjusted Net Revenue KRW")

def components():
    return {
        NOTE:("text",{"text":"**관리용 집계이며 법적 세금계산서 취소·수금·회계 매출 확정이 아닙니다.** "
              "원래 발행 안내 메일 수신월(KST)에 취소를 귀속합니다. "
              "첫 그래프는 기준값이 검증된 월만 비교하며, 기준값 없는 월의 취소 후보는 두 번째 그래프에만 표시합니다. "
              "단위: KRW, VAT 제외. 취소 차감액은 양수로 표시하며 조정 Revenue는 발행 Revenue에서 차감한 값입니다. "
              "원본 메일 전체 범위와 공식 수정세금계산서는 별도 검증 대상입니다."}),
        COMPARE:("column",{"table_name":TABLE,"group_by":[MONTH],
                 "series":[{"field_name":f,"rollup":"SUM"} for f in AMOUNTS],
                 "filter":{"conjunction":"and","conditions":[
                     {"field_name":"Issued Net Revenue KRW","operator":"isNotEmpty"},
                     {"field_name":"Adjusted Net Revenue KRW","operator":"isNotEmpty"}]}}),
        CANDIDATES:("column",{"table_name":TABLE,"group_by":[MONTH],
                 "series":[{"field_name":AMOUNTS[1],"rollup":"SUM"}]})
    }

def preflight():
    from qq_mail_ingest import auth, list_all
    from sales_metrics_sync import (table_catalog,table_path,sheets_session,req_sheet,
                                    UNIFIED_SHEET,equivalent)
    from monthly_revenue_actual_sync import read_canonical_sources
    expected=project(req_sheet(sheets_session(),UNIFIED_SHEET,SOURCE,120),
                     read_canonical_sources())
    token,root=auth()
    ids=table_catalog(token,root).get(TABLE,[])
    if len(ids)!=1:raise RuntimeError("CANCEL_CHART_TARGET_NOT_READY")
    path=table_path(root,ids[0])
    fields=list_all(path+"/fields",token,"cancel_chart_schema")
    types={f.get("field_name"):f.get("type") for f in fields}
    if len(types)!=len(fields) or any(types.get(k)!=v for k,v in FIELDS):
        raise RuntimeError("CANCEL_CHART_SCHEMA")
    records=index_target(list_all(path+"/records",token,"cancel_chart_source"),expected)
    if set(records)!={r["Source Key"] for r in expected} or any(
        not equivalent(records[r["Source Key"]]["fields"],r) for r in expected):
        raise RuntimeError("CANCEL_CHART_SOURCE_PARITY")
    print("CANCEL_CHART_SOURCE_PASS months="+str(len(expected)))

def block_index(payload):
    out={}
    for node in collect(payload):
        key=node.get("block_id") or node.get("id")
        if not isinstance(key,str) or not key.startswith(("cht","blk")) or "type" not in node:
            continue
        name=node.get("name")
        if name not in components() or name in out:
            raise RuntimeError("CANCEL_CHART_FOREIGN_OR_DUPLICATE_BLOCK")
        if node["type"]!=components()[name][0]:
            raise RuntimeError("CANCEL_CHART_BLOCK_TYPE")
        out[name]=key
    return out

def normalized_config(value):
    if isinstance(value,str):
        try:return json.loads(value)
        except ValueError:return None
    return value

def contains(actual,expected):
    if isinstance(expected,dict):
        return isinstance(actual,dict) and all(k in actual and contains(actual[k],v)
                                              for k,v in expected.items())
    if isinstance(expected,list):
        return isinstance(actual,list) and len(actual)==len(expected) and all(
            contains(a,b) for a,b in zip(actual,expected))
    return actual==expected

def verify_config(did,bid,expected):
    payload=cli("+dashboard-block-get","--base-token",BASE,"--dashboard-id",did,"--block-id",bid)
    configs=[normalized_config(n.get("data_config")) for n in collect(payload)
             if "data_config" in n]
    # Verify the stored source, series, filter, and grouping, not merely name/type.
    if not any(contains(c,expected) for c in configs):
        raise RuntimeError("CANCEL_CHART_CONFIG_READBACK_MISMATCH")

def reconcile(did,mode):
    before=block_index(cli("+dashboard-block-list","--base-token",BASE,"--dashboard-id",did))
    if mode=="plan":
        for name,bid in before.items():verify_config(did,bid,components()[name][1])
        print("CANCEL_CHART_PLAN existing="+str(len(before))+" writes=0")
        return
    # Existing widgets are never overwritten or deleted. Unexpected config is HOLD.
    for name,bid in before.items():verify_config(did,bid,components()[name][1])
    for name,(kind,config) in components().items():
        if name in before:continue
        cli("+dashboard-block-create","--base-token",BASE,"--dashboard-id",did,
            "--name",name,"--type",kind,"--data-config",
            json.dumps(config,ensure_ascii=False,separators=(",",":")))
    after=block_index(cli("+dashboard-block-list","--base-token",BASE,"--dashboard-id",did))
    if set(after)!=set(components()) or any(after[n]!=b for n,b in before.items()):
        raise RuntimeError("CANCEL_CHART_BLOCK_READBACK")
    for name,bid in after.items():verify_config(did,bid,components()[name][1])
    print("CANCEL_CHART_READBACK_PASS blocks="+str(len(after))+" source_record_writes=0")
    print("CANCEL_CHART_URL=https://ocnz4cb25scn.feishu.cn/base/"+BASE+"?table="+did)

def main():
    if os.getenv("FEISHU_BASE_APP_TOKEN")!=BASE:
        raise RuntimeError("CANCEL_CHART_UNKNOWN_BASE")
    mode=os.getenv("FEISHU_DASHBOARD_MODE","plan")
    if mode not in ("plan","apply"):raise RuntimeError("CANCEL_CHART_MODE")
    preflight()
    did=find_named(cli("+dashboard-list","--base-token",BASE),TITLE)
    if not did:
        if mode=="plan":
            print("CANCEL_CHART_PLAN missing_dashboard=1 writes=0")
            return
        cli("+dashboard-create","--base-token",BASE,"--name",TITLE)
        did=find_named(cli("+dashboard-list","--base-token",BASE),TITLE)
    if not did or not did.startswith("blk"):raise RuntimeError("CANCEL_CHART_DASHBOARD_READBACK")
    reconcile(did,mode)

if __name__=="__main__":
    main()
