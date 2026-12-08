#!/usr/bin/env python3
"""Single repository scheduler.

GitHub ran only about 1 in 10 of this repository's declared cron starts
(143 of 1,494 in 24h on 2026-12-08), because it holds over 100 schedules.
Workflows listed in SCHEDULE keep their original cron expressions here
instead of in their own ``on.schedule``. This script runs from one cron in
scheduler.yml (or an external workflow_dispatch). For each workflow it finds
the latest tick of its cron at or before now; if no main-branch
schedule/workflow_dispatch run was created since that tick, it dispatches
one. Missed ticks therefore catch up once, never in a burst per tick.

Only workflows whose YAML and scripts do not branch on the event name and
take no dispatch inputs are listed, so a dispatched run behaves exactly like
a scheduled one. tests keep it that way.
"""
import datetime as dt
import json
import os
import sys

REPO = "kimtk94/Codex"
UTC = dt.timezone.utc
MAX_DISPATCH_PER_RUN = 15  # catch-up after an outage is spread over runs
LOOKBACK_DAYS = 8

# workflow file -> cron expressions (UTC), in priority order:
# mail and SFDC chain first, then sheets/Feishu, then dashboards and audits.
SCHEDULE = {
    "sfdc-email-decisions-sync.yml": ["7,37 * * * *"],
    "sfdc_api_free_followup.yml": ["7,37 * * * *"],
    "unified-sales-followup.yml": ["17,47 * * * *"],
    "sfdc-quotation-email-import.yml": ["25 * * * *"],
    "sfdc-quote-status-audit.yml": ["22,52 * * * *"],
    "sfdc-quote-contact-candidate-audit.yml": ["27,57 * * * *"],
    "bi-service-reconcile.yml": ["15,45 * * * *"],
    "mail-pipeline-stage-evidence.yml": ["25,55 * * * *"],
    "css-raw-mail-checkpoint-health.yml": ["12 * * * *"],
    "jiin-crm-checkpoint-health.yml": ["5 * * * *"],
    "nba-schedule-health.yml": ["35 * * * *"],
    "feishu-automation-run-history.yml": ["12 * * * *"],
    "css-web-body-sync.yml": ["47 0,6,12,18 * * *"],
    "css-project-web-export-v4.yml": ["25 23,3,8 * * *"],
    "contract-po-tracker.yml": ["15 2,10 * * *"],
    "feishu-latest-four.yml": ["10 2,5,8,11,14,17,20,23 * * *"],
    "feishu-latest-four-schema.yml": ["35 */2 * * *"],
    "feishu-sheets-discovery.yml": ["5 1,4,7,10,13,16,19,22 * * *"],
    "feishu-base-readonly.yml": ["5 */6 * * *"],
    "feishu-base-three-tables.yml": ["35 1,7,13,19 * * *"],
    "feishu-two-sheets-readonly.yml": ["45 2,8,14,20 * * *"],
    "integrity-hold-board.yml": ["20 0,4,9 * * *"],
    "css-live-freshness-evidence.yml": ["12 1,7,13,19 * * *"],
    "css-mail-migration-inventory.yml": ["55 2 * * *"],
    "css-october-revenue-completeness.yml": ["35 0,8 * * *"],
    "css-operational-acceptance.yml": ["10 23,3,8 * * *"],
    "css-p0-parallel-verification.yml": ["20 0,8 * * *"],
    "css-parallel-four-track-audit.yml": ["35 15 * * *"],
    "css-personal-invoice-receipt-audit.yml": ["50 2 * * *"],
    "css-preview-release-readonly.yml": ["30 0 * * *"],
    "css-sfdc-report-sink-parity.yml": ["55 0,4,9 * * *"],
    "css-source-backed-api-contract.yml": ["15 0 * * *"],
    "css-unanswered-reply-review.yml": ["20 0,7 * * 1-5"],
    "css-vercel-build-scope-guard.yml": ["40 1 * * *"],
    "feishu-etax-tracking-original-proof.yml": ["45 0 * * *"],
    "feishu-mail-identity-gap-audit.yml": ["21 1,13 * * *"],
    "lead-sent-dates.yml": ["45 8 * * 1-5"],
    "parallel-sales-verification.yml": ["5 2,5,10 * * *"],
    "payment-receipt-evidence-review.yml": ["50 0 * * *"],
    "po-body-multiplicity-audit.yml": ["50 2,11 * * *"],
    "po-original-mime-review.yml": ["55 1 * * *"],
    "po-project-gap-audit.yml": ["15 2,11 * * *"],
    "qq-2025-invoice-backfill.yml": ["20 3 * * *"],
    "qq-2026-invoice-backfill.yml": ["31 1 * * *"],
    "qq-replay-writer-boundary-audit.yml": ["45 2 * * *"],
    "sfdc-2026-krw-price-candidates.yml": ["25 12 * * *"],
    "sfdc-oppo-quote-popular-patterns.yml": ["15 12 * * *"],
    "sif-evidence-tracker.yml": ["25 1,9 * * *"],
    "sif-po-issue-diagnosis.yml": ["45 2,11 * * *"],
}


def expand(field, lo, hi):
    out = set()
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/")
            step = int(s)
        if part == "*":
            a, b = lo, hi
        elif "-" in part:
            a, b = map(int, part.split("-"))
        else:
            a = int(part)
            b = hi if step != 1 else a
        if not (lo <= a <= b <= hi) or step < 1:
            raise ValueError("CRON_FIELD_INVALID")
        out.update(range(a, b + 1, step))
    return out


def parse(cron):
    f = cron.split()
    if len(f) != 5:
        raise ValueError("CRON_INVALID")
    dow = {d % 7 for d in expand(f[4], 0, 7)}
    return (expand(f[0], 0, 59), expand(f[1], 0, 23), expand(f[2], 1, 31),
            expand(f[3], 1, 12), dow, f[2] == "*", f[4] == "*")


def matches(spec, t):
    mi, hr, dom, mon, dow, dom_any, dow_any = spec
    if t.minute not in mi or t.hour not in hr or t.month not in mon:
        return False
    d_ok, w_ok = t.day in dom, (t.isoweekday() % 7) in dow
    if dom_any or dow_any:
        return d_ok and w_ok
    return d_ok or w_ok  # cron OR rule when both day fields are restricted


def last_tick(crons, now):
    """Latest minute <= now matching any of the crons, or None."""
    specs = [parse(c) for c in crons]
    t = now.replace(second=0, microsecond=0)
    for _ in range(LOOKBACK_DAYS * 24 * 60):
        if any(matches(s, t) for s in specs):
            return t
        t -= dt.timedelta(minutes=1)
    return None


def due(workflow, crons, now, runs):
    """runs: recent runs of this workflow (GitHub API dicts)."""
    tick = last_tick(crons, now)
    if tick is None:
        return False, None
    for r in runs:
        if r.get("head_branch") != "main" or r.get("event") not in ("schedule", "workflow_dispatch"):
            continue
        created = dt.datetime.strptime(r["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        if created >= tick or r.get("status") in ("queued", "in_progress", "waiting", "pending"):
            return False, tick
    return True, tick


def api(method, path, **kw):
    import requests  # imported here so the table can be read without it
    r = requests.request(method, "https://api.github.com/repos/" + REPO + path, timeout=30,
                         headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"],
                                  "Accept": "application/vnd.github+json"}, **kw)
    r.raise_for_status()
    return r


def main():
    now = dt.datetime.now(UTC)
    dispatched, skipped, errors = [], 0, []
    for workflow, crons in SCHEDULE.items():
        if len(dispatched) >= MAX_DISPATCH_PER_RUN:
            break
        try:
            runs = api("GET", f"/actions/workflows/{workflow}/runs",
                       params={"branch": "main", "per_page": 20}).json()["workflow_runs"]
            go, tick = due(workflow, crons, now, runs)
            if not go:
                skipped += 1
                continue
            api("POST", f"/actions/workflows/{workflow}/dispatches", json={"ref": "main"})
            dispatched.append(workflow)
            print(f"SCHEDULER_DISPATCH {workflow} tick={tick:%Y-%m-%dT%H:%MZ}")
        except Exception as exc:  # one workflow's API error must not stop the rest
            errors.append(workflow)
            print(f"SCHEDULER_ERROR {workflow} {type(exc).__name__}")
    print("SCHEDULER_SUMMARY " + json.dumps({"dispatched": len(dispatched), "not_due": skipped,
                                            "errors": len(errors)}, sort_keys=True).replace("{", "(").replace("}", ")"))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
