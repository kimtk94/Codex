#!/usr/bin/env python3
"""Read-only classification of upstream failure. Never grants apply authority."""
import json
import os
import sys
import urllib.request
from collections import Counter

REQUIRED = (
    "Read authorized subscription mail and conditionally stage",
    "Audit staged Lead-Opportunity-Quote relationships (read only)",
    "Refresh generated SFDC relationship views",
    "Assess QQ mail contact evidence (read only)",
    "Check QQ exact ID thread evidence (read only)",
    "Refresh same-subject review snapshot",
    "Check current 09/12/17 report slot after staging",
)
DASHBOARD = "Refresh and verify native Quote trend dashboards"

def classify(run, jobs, repository):
    def hold(reason):
        return {"state": reason, "apply_authorized": False}
    if (run.get("name") != "SFDC Three Report Mail Digestion"
            or run.get("head_branch") != "main"
            or run.get("event") not in {"schedule", "push", "workflow_dispatch"}
            or run.get("conclusion") != "failure"
            or run.get("status") != "completed"
            or (run.get("head_repository") or {}).get("full_name") != repository
            or (run.get("repository") or {}).get("full_name") != repository):
        return hold("UPSTREAM_IDENTITY_HOLD")
    stage = [j for j in jobs if j.get("name") == "validate-and-stage"]
    if len(stage) != 1 or stage[0].get("conclusion") != "failure":
        return hold("STAGE_JOB_HOLD")
    steps = stage[0].get("steps") or []
    names = Counter(s.get("name") for s in steps)
    if any(names[n] != 1 for n in (*REQUIRED, DASHBOARD)):
        return hold("STEP_IDENTITY_HOLD")
    by_name = {s["name"]:s for s in steps}
    if any(by_name[n].get("conclusion") != "success" for n in REQUIRED):
        return hold("SOURCE_STAGE_HOLD")
    if (by_name[DASHBOARD].get("conclusion") != "failure"
            or any(s.get("conclusion") == "failure" and s.get("name") != DASHBOARD for s in steps)):
        return hold("NOT_ISOLATED_DASHBOARD_FAILURE")
    positions = [by_name[n].get("number") for n in (*REQUIRED,DASHBOARD)]
    if any(type(n) is not int for n in positions) or positions != sorted(set(positions)):
        return hold("STEP_ORDER_HOLD")
    if any(j.get("conclusion") not in {"success","skipped"} for j in jobs if j is not stage[0]):
        return hold("OTHER_JOB_FAILURE_HOLD")
    return {"state":"STAGE_SUCCESS_DASHBOARD_FAILURE_REVIEW",
            "source_steps_verified":len(REQUIRED), "apply_authorized":False}

def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        run=json.load(f)["workflow_run"]
    rid=run.get("id")
    attempt=run.get("run_attempt")
    if type(rid) is not int or rid <= 0 or type(attempt) is not int or attempt <= 0:
        raise RuntimeError("RUN_ID_HOLD")
    url=f"{os.environ['GITHUB_API_URL']}/repos/{repo}/actions/runs/{rid}/attempts/{attempt}/jobs?per_page=100"
    req=urllib.request.Request(url,headers={"Authorization":"Bearer "+os.environ["GH_TOKEN"],
        "Accept":"application/vnd.github+json"})
    with urllib.request.urlopen(req,timeout=30) as resp:
        data=json.load(resp)
    jobs=data.get("jobs")
    if not isinstance(jobs,list) or data.get("total_count") != len(jobs) or len(jobs)>100:
        raise RuntimeError("JOB_LIST_INCOMPLETE")
    result=classify(run,jobs,repo)
    print("LEAD_STAGE_ISOLATION_REVIEW="+json.dumps(result,sort_keys=True))
    # This diagnostic has no write path. A review state is not live sink parity.

if __name__=="__main__":
    try:
        main()
    except Exception:
        print("LEAD_STAGE_ISOLATION_REVIEW_FAILED",file=sys.stderr)
        sys.exit(1)
