#!/usr/bin/env python3
"""Centralize selected GitHub Actions outcomes in one dedicated Sheets status tab.

Strictly a status ledger: no user mail, sales CRM mutation or source-sheet edits.
A successful workflow run is NOT formal task acceptance.
"""
import base64
import datetime as dt
import json
import os
import sys
from urllib.parse import quote
import requests
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

REPO="kimtk94/Codex"
BOOK="1Fo0Tc6PQ3Ek0-33lmegScM_z8ST-ShUYQ0K3kD4PqnI"
TAB="Automation Workflow Runs"
UTC=dt.timezone.utc
KST=dt.timezone(dt.timedelta(hours=9))
HEADERS=["Workflow","Domain","Run State","Last Run UTC","Age Hours",
         "GitHub Run URL","Event","Checked KST","Verification Boundary","Workflow File"]
# A status row never claims user-facing email was sent or SFDC values saved.
from css_writer_schedule_watchdog import qq_sync_health, QQ_SYNC

WORKFLOWS=(
 ("QQ Mail Source","Mail","css-mail-readonly.yml",6,"Read-only IMAP/source probe"),
 ("SFDC 3-Report Ingest","Report","sfdc-three-report-email-digestion.yml",8,"3-report staging; not Salesforce writeback"),
 ("Lead Personal Audit","Lead","lead-unsent-gap-refresh.yml",8,"Exact personal sender evidence; no emails sent"),
 ("NBA Pipeline","Follow-up","nba-verified-pool-pipeline.yml",8,"Pool validation and approved scheduled staging"),
 ("Email Decision Sync","Mail","sfdc-email-decisions-sync.yml",4,"QQ/SFDC review-ledger parity; no user sends"),
 ("BI Mail Review Sync","Mail","bi-mail-review-sync.yml",4,"QQ mail exclusion decision audit; test and apply tracked separately"),
 ("Revenue / Parallel QA","Revenue","parallel-sales-verification.yml",12,"Read-only 4-track verification; not bank receipt"),
 ("Verified Net Revenue VAT","Revenue","css-revenue-net-vat.yml",12,"Source invoice filename + monthly gross parity; VAT-exclusive; not cash receipt"),
 ("Feishu Schema Audit","Payment","feishu-latest-four-schema.yml",4,"Raw table schema QA; failures block payment certification"),
 ("Feishu Payment/eTax Base Proof","Payment","feishu-payment-audit.yml",24,"Payment schema separate from eTax monthly proof; failed eTax Base must remain visible"),
 ("Feishu Project Sync","Projects","feishu-project-sync.yml",24,"Legacy workflow; replaced by Feishu Unified; not current project source proof"),
 ("Feishu Unified Writer","Payment","feishu-sources-unified.yml",6,"ACTIVE schedule 8/day. Exact source-to-mirror postcheck required; successful CI-only dispatch is NOT a writer materialization, no bank proof"),
 ("Feishu Recovery Watchdog","Automation","css-recurring-sources-watchdog.yml",6,"ACTIVE 3h check plus independent workflow_run; completed tests alone do not prove monitor/dispatch or source parity"),
 ("CSS Original/Mirror Audit","Audit","css-live-freshness-evidence.yml",8,"ACTIVE scheduled 4/day; snapshot mismatches remain HOLD, green job is not business acceptance"),
 ("QQ 2026 Historical Backfill","Mail","qq-mail-2026-backfill.yml",12,"ACTIVE 6h guarded backfill; skipped writer means no ingestion; historical UID missing is NOT customer leads"),
 ("Web Body Sync","Web","css-web-body-sync.yml",24,"Source-body caching/availability, not browser E2E"),
 ("CSS API Source Contract","Web","css-source-backed-api-contract.yml",36,"Real Sheets + local handler contract; NOT Vercel OAuth/Preview E2E"),
 ("Web Console CI","Web","css-central-operations-console-tests.yml",72,"Mock/static tests only; authenticated E2E pending"),
 ("CSS P0 Parallel","Automation","css-p0-parallel-verification.yml",18,"Eight independent execution results; none is formal acceptance"),
 ("CSS Release Policy","Release","css-vercel-build-scope-guard.yml",30,"CSS Production auto-deploy denied; Vercel Preview E2E not certified"),
 ("Operational Acceptance","Acceptance","css-operational-acceptance.yml",12,"Source readiness flags; payment and Preview RELEASE may remain BLOCK"),
 ("Payment Reconciliation","Payment","sales-payment-reconciliation.yml",24,"Derived finance QC, receipt and ownership not certified"),
 ("QQ General Mail Sync","Mail",QQ_SYNC,1.5,"Scheduled sync and independent mail audit execution only; no full UID/body completeness or auto replay"),

)


def parse_time(raw):
    if not raw:raise ValueError("EMPTY_RUN_TIMESTAMP")
    return dt.datetime.fromisoformat(raw.replace("Z","+00:00")).astimezone(UTC)


def evaluate_runs(runs, now, threshold_hours):
    valid=[r for r in runs if r.get("head_branch")=="main"]
    valid.sort(key=lambda r:r.get("created_at") or "",reverse=True)
    if not valid:
        return "NOT_RUN","",None,"",None
    top=valid[0]
    if top.get("status")!="completed":
        return "IN_PROGRESS",top.get("updated_at") or top.get("created_at") or "",None,top.get("event") or "",top
    t=parse_time(top.get("updated_at") or top.get("created_at"))
    age=round((now-t).total_seconds()/3600,1)
    conclusion=top.get("conclusion")
    status={"success":"PASS_EXECUTION_ONLY","failure":"FAILED","cancelled":"CANCELLED",
            "timed_out":"FAILED","action_required":"BLOCKED",
            "skipped":"SKIPPED"}.get(conclusion,"UNVERIFIED")
    if age>threshold_hours and status=="PASS_EXECUTION_ONLY":
        status="STALE"
    return status,t.strftime("%Y-%m-%dT%H:%M:%SZ"),age,top.get("event") or "",top


def bi_job_result(jobs):
    """Return only job conclusions; never infer user mail or CRM write success."""
    if not isinstance(jobs,list):
        return "JOB_DETAILS_UNAVAILABLE"
    by_name={}
    for job in jobs:
        if not isinstance(job,dict):continue
        name=job.get("name")
        if name in ("test","sync"):
            if name in by_name:
                return "AMBIGUOUS_JOB_DETAILS_REVIEW"
            by_name[name]=job.get("conclusion") if job.get("status")=="completed" else "in_progress"
    sync=by_name.get("sync","not_seen")
    checks=by_name.get("test","not_seen")
    # A successful operational sync never overrides a failed test run; overall
    # workflow state remains FAILED, with the factual job-level distinction.
    return "BI_JOB_DETAILS_SYNC_"+str(sync).upper()+"_TEST_"+str(checks).upper()


def github_job_fetch(run_id):
    if not isinstance(run_id,int) or run_id<=0:
        raise ValueError("INVALID_ACTIONS_RUN_ID")
    gh=os.environ.get("GITHUB_TOKEN")
    if not gh:raise RuntimeError("GITHUB_READ_TOKEN_MISSING")
    url="https://api.github.com/repos/"+REPO+"/actions/runs/"+str(run_id)+"/jobs"
    response=requests.get(url,headers={"Accept":"application/vnd.github+json",
        "Authorization":"Bearer "+gh,"X-GitHub-Api-Version":"2022-11-28"},
        params={"per_page":60},timeout=25)
    response.raise_for_status()
    result=response.json()
    jobs=result.get("jobs")
    if not isinstance(jobs,list) or result.get("total_count",0)>len(jobs):
        raise RuntimeError("INCOMPLETE_ACTIONS_JOB_EVIDENCE")
    return jobs


def latest_recent_success_evidence(runs, now, max_hours=12):
    """Evidence for an overlapping succeeded run, not a status override."""
    candidates=[]
    for x in runs:
        if x.get("head_branch")!="main" or x.get("status")!="completed" or x.get("conclusion")!="success":
            continue
        rid=x.get("id")
        if not isinstance(rid,int) or rid<=0:continue
        try:
            stamp=parse_time(x.get("updated_at") or x.get("created_at"))
            age=round((now-stamp).total_seconds()/3600,1)
        except (ValueError,TypeError):
            continue
        if 0<=age<=max_hours:
            candidates.append((stamp,rid,age))
    if not candidates:return "NO_RECENT_SUCCESS_EVIDENCE"
    stamp,rid,age=max(candidates)
    return "RECENT_SUCCESS_RUN_ID="+str(rid)+"; AGE_H="+str(age)+"; CANCELLED_OR_SKIPPED_NOT_CERTIFIED"


def feishu_writer_job_result(jobs):
    """Return fixed-label proof of executed jobs, never actual finance acceptance.

    GitHub marks a manual no-apply run green when only tests executed.
    Only all-four writer jobs completed successfully can be labeled as a
    successful materialization *execution*. Original source parity is still
    independently checked inside the ingest stage.
    """
    if not isinstance(jobs,list):
        return "JOB_DETAILS_UNAVAILABLE"
    required={"ingest","payment","lifecycle","monthly"}
    observed={}
    for job in jobs:
        if not isinstance(job,dict):return "JOB_DETAILS_UNAVAILABLE"
        name=job.get("name")
        if name in required:
            if name in observed:return "AMBIGUOUS_JOB_DETAILS_REVIEW"
            observed[name]=job.get("conclusion") if job.get("status")=="completed" else "in_progress"
    if observed.keys() != required:
        return "INCOMPLETE_WRITER_JOB_EVIDENCE"
    if all(status=="success" for status in observed.values()):
        return "ALL_FOUR_WRITER_JOBS_SUCCESS"
    if all(status=="skipped" for status in observed.values()):
        return "CI_ONLY_NO_APPLY"
    if "failure" in observed.values() or "timed_out" in observed.values():
        return "WRITER_JOB_FAILED"
    if "in_progress" in observed.values():return "WRITER_IN_PROGRESS"
    return "PARTIAL_WRITER_SCOPE_HOLD"


def watchdog_monitor_job_result(jobs):
    """A green tests-only watchdog run has not performed scheduled monitoring."""
    if not isinstance(jobs,list):
        return "JOB_DETAILS_UNAVAILABLE"
    matches=[j for j in jobs if isinstance(j,dict) and j.get("name")=="monitor"]
    if len(matches)!=1:
        return "MONITOR_JOB_AMBIGUOUS_OR_MISSING"
    job=matches[0]
    if job.get("status")!="completed":
        return "MONITOR_IN_PROGRESS"
    return {"success":"MONITOR_EXECUTED",
            "skipped":"MONITOR_SKIPPED",
            "failure":"MONITOR_FAILED",
            "cancelled":"MONITOR_CANCELLED"}.get(job.get("conclusion"),
                                                   "MONITOR_UNVERIFIED")


JOB_HISTORY_LIMIT=16

def last_executed_job_success(runs, now, threshold, job_fetch, classifier, success):
    """Supplement current outcome with a bounded, independently job-proved success.

    Never replace the latest failed/running/no-apply outcome. Unknown newer
    successful-run scope blocks a claim that an older success is the last.
    """
    if job_fetch is None:
        return "LAST_JOB_SUCCESS_NOT_FETCHED"
    candidates=sorted((r for r in runs if r.get("head_branch")=="main"
                       and r.get("status")=="completed" and r.get("conclusion")=="success"),
                      key=lambda r:r.get("created_at") or "", reverse=True)
    for r in candidates[:JOB_HISTORY_LIMIT]:
        rid=r.get("id")
        if type(rid) is not int or rid<=0:
            return "LAST_JOB_SUCCESS_SCOPE_HOLD"
        try:
            proof=classifier(job_fetch(rid))
            stamp=parse_time(r.get("updated_at") or r.get("created_at"))
        except (requests.RequestException,RuntimeError,ValueError,TypeError):
            return "LAST_JOB_SUCCESS_SCOPE_HOLD"
        if proof==success:
            age=(now-stamp).total_seconds()/3600
            if age<0:return "LAST_JOB_SUCCESS_SCOPE_HOLD"
            return ("LAST_JOB_SUCCESS_RUN_ID="+str(rid)+"; LAST_JOB_SUCCESS_UTC="+
                    stamp.strftime("%Y-%m-%dT%H:%M:%SZ")+"; LAST_JOB_SUCCESS_AGE_H="+
                    str(round(age,2))+"; LAST_JOB_SUCCESS_FRESHNESS="+
                    ("STALE" if age>threshold else "WITHIN_THRESHOLD"))
        if proof not in {"CI_ONLY_NO_APPLY","MONITOR_SKIPPED"}:
            return "LAST_JOB_SUCCESS_SCOPE_HOLD"
    return "LAST_JOB_SUCCESS_NOT_OBSERVED_WITHIN_BOUNDED_HISTORY"


def make_rows(fetch, now, job_fetch=None):
    # Cache successful fetches for this publication only; errors fail closed.
    if job_fetch is not None:
        original_fetch=job_fetch
        cache={}
        def job_fetch(rid):
            if rid not in cache:
                cache[rid]=original_fetch(rid)
            return cache[rid]
    rows=[]
    seen=set()
    for label,group,filename,threshold,boundary in WORKFLOWS:
        if filename in seen:raise ValueError("DUPLICATE_WORKFLOW_FILENAME")
        seen.add(filename)
        runs=fetch(filename)
        state,time,age,event,run=evaluate_runs(runs,now,threshold)
        url=""
        if run:
            rid=run.get("id")
            if not isinstance(rid,int) or rid<=0:raise ValueError("INVALID_ACTIONS_RUN_ID")
            url="https://github.com/"+REPO+"/actions/runs/"+str(rid)
        detail=boundary
        if state in ("CANCELLED","SKIPPED"):
            detail=detail+"; "+latest_recent_success_evidence(runs,now)
        if filename=="bi-mail-review-sync.yml" and run is not None:
            if job_fetch is None:
                detail=boundary+"; BI_JOB_DETAILS_NOT_FETCHED"
            else:
                try:
                    detail=boundary+"; "+bi_job_result(job_fetch(run["id"]))
                except (requests.RequestException,RuntimeError,ValueError):
                    # Keep run-level FAILED/STALE unchanged if job API unavailable.
                    detail=boundary+"; BI_JOB_DETAILS_UNAVAILABLE"
        if filename=="feishu-sources-unified.yml" and run is not None:
            if job_fetch is None:
                detail=boundary+"; MATERIALIZATION_JOB_SCOPE_UNVERIFIED"
            else:
                try:
                    proof=feishu_writer_job_result(job_fetch(run["id"]))
                except (requests.RequestException,RuntimeError,ValueError):
                    proof="JOB_DETAILS_UNAVAILABLE"
                detail=boundary+"; "+proof
                if state in ("PASS_EXECUTION_ONLY","STALE"):
                    if proof=="CI_ONLY_NO_APPLY":
                        state="NO_APPLY"
                    elif proof!="ALL_FOUR_WRITER_JOBS_SUCCESS":
                        state="UNVERIFIED_WRITER_SCOPE"
        if filename=="css-recurring-sources-watchdog.yml" and run is not None:
            if job_fetch is None:
                detail=boundary+"; MONITOR_JOB_SCOPE_UNVERIFIED"
            else:
                try:
                    proof=watchdog_monitor_job_result(job_fetch(run["id"]))
                except (requests.RequestException,RuntimeError,ValueError):
                    proof="JOB_DETAILS_UNAVAILABLE"
                detail=boundary+"; "+proof
                if state in ("PASS_EXECUTION_ONLY","STALE"):
                    if proof=="MONITOR_SKIPPED":
                        state="NO_MONITOR"
                    elif proof!="MONITOR_EXECUTED":
                        state="UNVERIFIED_MONITOR_SCOPE"
        if filename=="feishu-sources-unified.yml":
            detail+="; "+last_executed_job_success(runs,now,threshold,job_fetch,
                feishu_writer_job_result,"ALL_FOUR_WRITER_JOBS_SUCCESS")
        if filename=="css-recurring-sources-watchdog.yml":
            detail+="; "+last_executed_job_success(runs,now,threshold,job_fetch,
                watchdog_monitor_job_result,"MONITOR_EXECUTED")
        if filename == QQ_SYNC:
            proof = qq_sync_health(runs,now,job_fetch or (lambda rid: None))
            detail = boundary+"; "+proof["state"]
            age = proof["schedule_age_hours"]
            sync_states = {"RECENT_SCHEDULE_EXECUTION":"PASS_EXECUTION_ONLY",
                           "STALE_WARNING":"STALE","STALE_CRITICAL":"STALE",
                           "RUNNING":"IN_PROGRESS","STALLED_RUN_HOLD":"STALE",
                           "NO_SCHEDULE_HISTORY_HOLD":"NOT_RUN",
                           "LATEST_SCHEDULE_FAILURE_HOLD":"FAILED"}
            state = sync_states.get(proof["state"],"UNVERIFIED_WRITER_SCOPE")
        rows.append([label,group,state,time,str(age) if age is not None else "",
                     url,event,now.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S KST"),
                     detail,filename])
    # Legacy row status/URL remains that workflow's own history. Explicitly
    # point readers to the active replacement, not a false overdue finance job.
    unified=next(r for r in rows if r[9]=="feishu-sources-unified.yml")
    for row in rows:
        if row[9] in {"sales-payment-reconciliation.yml","feishu-project-sync.yml"}:
            row[8]+="; LEGACY_NOT_RECURRING_AUTHORITY; ACTIVE_PATH=Feishu Unified Writer; ACTIVE_RUN_STATE="+unified[2]
            if unified[5]:row[8]+="; ACTIVE_RUN="+unified[5]
    return [HEADERS]+rows


# Fetch active recurring production events separately so PR/push CI traffic
# cannot hide the last *scheduled* materialization or monitoring execution.
# Legacy workflows keep the original behavior for backward compatibility.
RECURRING_EVENTS={
    "feishu-sources-unified.yml": ("schedule","workflow_dispatch"),
    "css-recurring-sources-watchdog.yml": ("schedule","workflow_dispatch","workflow_run"),
    "css-live-freshness-evidence.yml": ("schedule","workflow_dispatch"),
    "qq-mail-2026-backfill.yml": ("schedule","workflow_dispatch"),
    QQ_SYNC: ("schedule",),
}


def github_fetch(filename):
    gh=os.environ.get("GITHUB_TOKEN")
    if not gh:raise RuntimeError("GITHUB_READ_TOKEN_MISSING")
    url="https://api.github.com/repos/"+REPO+"/actions/workflows/"+quote(filename)+"/runs"
    events=RECURRING_EVENTS.get(filename, (None,))
    result=[]
    ids=set()
    for event in events:
        params={"branch":"main","per_page":40 if event else 12}
        if event:params["event"]=event
        response=requests.get(url,headers={"Accept":"application/vnd.github+json",
            "Authorization":"Bearer "+gh,"X-GitHub-Api-Version":"2022-11-28"},
            params=params,timeout=35)
        response.raise_for_status()
        data=response.json()
        rows=data.get("workflow_runs")
        if not isinstance(rows,list):raise RuntimeError("GITHUB_WORKFLOW_RUNS_MISSING")
        for row in rows:
            if not isinstance(row,dict):raise RuntimeError("GITHUB_WORKFLOW_RUN_INVALID")
            if event and (row.get("event")!=event or row.get("head_branch")!="main"):
                raise RuntimeError("GITHUB_PRODUCTION_RUN_SCOPE_INVALID")
            rid=row.get("id")
            if type(rid) is not int or rid<=0 or rid in ids:
                raise RuntimeError("GITHUB_WORKFLOW_RUN_ID_INVALID")
            ids.add(rid)
            result.append(row)
    return result


def google_client():
    raw=os.environ.get("CKD_DRIVE_SA_JSON")
    if not raw:raise RuntimeError("SHEET_WRITER_CREDENTIAL_MISSING")
    try:
        info=json.loads(raw)
    except (ValueError,TypeError):
        info=json.loads(base64.b64decode(raw))
    creds=service_account.Credentials.from_service_account_info(
        info,scopes=["https://www.googleapis.com/auth/spreadsheets"])
    return AuthorizedSession(creds)


def publish(session, rows):
    base="https://sheets.googleapis.com/v4/spreadsheets/"+BOOK
    metadata=session.get(base,params={"fields":"sheets.properties(title,sheetId,gridProperties)"},timeout=35)
    metadata.raise_for_status()
    options=[x["properties"] for x in metadata.json().get("sheets",[])
             if x.get("properties",{}).get("title")==TAB]
    if options:
        props=options[0]
        if props.get("gridProperties",{}).get("columnCount",0)<len(HEADERS):
            raise ValueError("WORKFLOW_HEALTH_COLUMN_CAPACITY_INVALID")
    else:
        create=session.post(base+":batchUpdate",json={"requests":[{"addSheet":{
            "properties":{"title":TAB,"gridProperties":{"rowCount":100,
                "columnCount":len(HEADERS),"frozenRowCount":1}}}}]},timeout=35)
        create.raise_for_status()
    location=base+"/values/"+quote("'"+TAB+"'!A1:J"+str(len(rows)),safe="")
    up=session.put(location,params={"valueInputOption":"RAW"},
        json={"values":rows},timeout=45)
    up.raise_for_status()
    check=session.get(location,timeout=45)
    check.raise_for_status()
    if check.json().get("values")!=rows:
        raise RuntimeError("CENTRAL_RUN_STATUS_READBACK_MISMATCH")
    return sum(r[2]=="FAILED" for r in rows[1:])


def main():
    now=dt.datetime.now(UTC)
    rows=make_rows(github_fetch,now,job_fetch=github_job_fetch)
    if len(rows)!=len(WORKFLOWS)+1:
        raise RuntimeError("WORKFLOW_COVERAGE_INVALID")
    if os.environ.get("CENTRAL_HEALTH_PREVIEW")=="true":
        # Fixed workflow metadata only, no Sheets client or credentials.
        selected=[{"label":r[0],"state":r[2],"run":r[5],"event":r[6],"detail":r[8]}
                  for r in rows[1:] if r[9] in {"feishu-sources-unified.yml",
                      "css-recurring-sources-watchdog.yml","sales-payment-reconciliation.yml",
                      "feishu-project-sync.yml",QQ_SYNC}]
        print("CENTRAL_JOB_SCOPE_PREVIEW="+json.dumps({"rows":selected,
              "tracked":len(rows)-1,"source_writes":0,"target_writes":0,
              "business_acceptance_certified":False},sort_keys=True))
        return
    if os.environ.get("GITHUB_REF") not in (None,"refs/heads/main"):
        raise RuntimeError("NONMAIN_HEALTH_WRITE_BLOCKED")
    failures=publish(google_client(),rows)
    print("CENTRAL_WORKFLOW_STATUS=WRITTEN READBACK_VERIFIED=true "+
          "TRACKED="+str(len(WORKFLOWS))+" FAILURES="+str(failures))
    # Recording a failed upstream workflow is an expected, valuable audit
    # outcome; it must not be mislabeled as failure of the publisher itself.


if __name__=="__main__":
    try:main()
    except Exception as e:
        print("CENTRAL_WORKFLOW_PUBLISH_FAILED="+type(e).__name__,file=sys.stderr)
        sys.exit(1)
