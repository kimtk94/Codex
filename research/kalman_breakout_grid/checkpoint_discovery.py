"""Read-only candidate discovery; never automatically promote an archive."""
import argparse
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlencode

WORKFLOW = ".github/workflows/kalman-breakout-grid-research.yml"
KINDS = {"training-backfill-smoke": {"training-backfill-smoke", "training-backfill-resume"},
         "training-warmup-smoke": {"training-warmup-smoke", "training-warmup-resume"},
         "training-warmup-candidate-chain": {"training-warmup-chain"}}
PAGE_LIMIT = 100

def discover(get, repo, branch):
    result = {}
    for name, allowed_jobs in KINDS.items():
        page = get(f"repos/{repo}/actions/artifacts?" + urlencode(
            {"name": name, "per_page": PAGE_LIMIT}))
        artifacts = page["artifacts"]
        candidates = []
        for a in artifacts:
            if (a.get("name") != name or a.get("expired") is not False
                    or not re.fullmatch(r"sha256:[0-9a-f]{64}", a.get("digest") or "")):
                continue
            w = a.get("workflow_run") or {}
            if w.get("head_branch") != branch or type(w.get("id")) is not int:
                continue
            candidates.append(a)
        candidates.sort(key=lambda a: (a.get("created_at", ""), a["id"]), reverse=True)
        selected = None
        for a in candidates:
            rid = a["workflow_run"]["id"]
            base = f"repos/{repo}/actions/runs/{rid}"
            run = get(base)
            if (run.get("status") != "completed" or run.get("event") != "pull_request"
                    or run.get("head_branch") != branch
                    or (run.get("head_repository") or {}).get("full_name") != repo
                    or (run.get("path") or "").split("@")[0] != WORKFLOW
                    or run.get("conclusion") not in ("success", "failure")):
                continue
            jobs = get(base + "/jobs?per_page=100")
            if jobs.get("total_count", 101) > len(jobs["jobs"]):
                raise ValueError("incomplete jobs page")
            if not any(j.get("name") in allowed_jobs and j.get("status") == "completed"
                       and j.get("conclusion") in ("success", "failure") for j in jobs["jobs"]):
                continue
            # Chain candidates have a separate lineage artifact and must never
            # be treated as the legacy warmup archive without a verified rebind.
            if name == "training-warmup-candidate-chain":
                chain_jobs = [j for j in jobs["jobs"] if j.get("name") in allowed_jobs
                              and j.get("status") == "completed"
                              and j.get("conclusion") in ("success", "failure")]
                if len(chain_jobs) != 1 or not any(
                    step.get("name") == "Verify quote lineage and HOLD transitions"
                    and step.get("conclusion") == "success"
                    for step in chain_jobs[0].get("steps", [])):
                    continue
            inventory = get(base + "/artifacts?per_page=100")
            if inventory.get("total_count", 101) > len(inventory["artifacts"]):
                raise ValueError("incomplete artifact page")
            matches = [x for x in inventory["artifacts"] if x.get("name") == name
                       and x.get("expired") is False]
            if len(matches) != 1 or matches[0].get("id") != a["id"] or matches[0].get("digest") != a["digest"]:
                continue
            selected = dict(run_id=rid, artifact_id=a["id"], digest=a["digest"],
                            created_at=a.get("created_at"), run_conclusion=run["conclusion"])
            if name == "training-warmup-candidate-chain":
                lineage = [x for x in inventory["artifacts"]
                           if x.get("name") == "training-warmup-lineage-chain"
                           and x.get("expired") is False]
                if (len(lineage) != 1 or type(lineage[0].get("id")) is not int
                        or lineage[0]["id"] <= 0
                        or not re.fullmatch(r"sha256:[0-9a-f]{64}", lineage[0].get("digest") or "")):
                    selected = None
                    continue
                selected.update(lineage_artifact_id=lineage[0]["id"],
                                lineage_digest=lineage[0]["digest"],
                                requires_training_rebind=True)
            break
        result[name] = dict(candidate=selected, scanned=len(artifacts),
                            total_count=page["total_count"],
                            truncated=page["total_count"] > len(artifacts))
    return dict(status="CANDIDATE_ONLY", repository=repo, branch=branch,
                candidates=result, note="Bounded metadata scan; not content or lineage validation. Explicit pins unchanged.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo")
    p.add_argument("branch")
    p.add_argument("output", type=Path)
    a = p.parse_args()
    def get(path):
        return json.loads(subprocess.check_output(["gh", "api", path], timeout=30))
    report = discover(get, a.repo, a.branch)
    a.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("CHECKPOINT_DISCOVERY " + json.dumps(report, sort_keys=True))

if __name__ == "__main__":
    main()
