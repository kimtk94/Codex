"""One explicitly pinned, read-only research rebind; never promote a failed run.
No provider requests, no strategy scoring, no validation/OOS, no existing pin writes.
"""
import json
import subprocess
import sys
from pathlib import Path
from warmup_chain import check_run, require_job, select_artifact
from training_eligibility import audit
from warmup_resume import validate_checkpoint
from warmup_rebind import rebind
from checkpoint_lineage import quote_inventory, compare_inventory, warmup_holds, compare_holds

REPO = "kimtk94/Codex"
BRANCH = "research/kalman-breakout-grid-tick-v1"
# Exact immutable inputs; not discovery, not a general failed-run allowance.
PINS = {
    "old-training": (46407523738, "training-backfill-smoke", 15373741262, "7b7ba3792fcf21632c4e65691499a39a48f72e910e53b36d33268810ca400609"),
    "new-training": (46444626586, "training-backfill-smoke", 15390852768, "367829d7f4f4cf311eb07ec24d6fa29a8adb766d37892a9af2a45cd4a8c12483"),
    "parent-warmup": (46593709084, "training-warmup-candidate-chain", 15460323368, "721fdb362a93800fe127001b0e512fcf0d0838b62caa44ac70ce9c99fa73eb65"),
    "latest-warmup": (46594801227, "training-warmup-candidate-chain", 15459739799, "a31ef2188a609fbb9e534f8d0efbc88285d9c22ce994926f8fcf6b4afc076fe2"),
    "latest-lineage": (46594801227, "training-warmup-lineage-chain", 15459834693, "a283fbf92b96b4b6063781a865d2c981a3e1aee3afbb3609a8d7256b68630b96"),
    "strict-proof": (46597854731, "training-strict-rebound-136h-37w", 15462980824, "85b61927bada15655a53dc9ae8e5187f707b8a7885f01e773cb58d906020d7ce"),
}

def failed_training_job(jobs):
    """Require the precise failed acquisition and successful quality diagnostics."""
    vals = [j for j in jobs if j.get("name") == "training-backfill-resume"
            and j.get("conclusion") != "skipped"]
    if len(vals) != 1 or vals[0].get("status") != "completed" or vals[0].get("conclusion") != "failure":
        raise ValueError("pinned failed training job identity HOLD")
    steps = vals[0].get("steps", [])
    for name, conclusion in (
        ("Validate restored quote pairs before network calls", "success"),
        ("Acquire at most five training hours including one eligible transient retry", "failure"),
        ("Compute training quote quality diagnostics", "success"),
    ):
        matches = [s for s in steps if s.get("name") == name]
        if len(matches) != 1 or matches[0].get("conclusion") != conclusion:
            raise ValueError("pinned failed training step HOLD")
    if not any(s.get("name") == "Run actions/upload-artifact@v4" and s.get("conclusion") == "success" for s in steps):
        raise ValueError("pinned failed training upload HOLD")

def select_pinned(items, name, aid, digest):
    result = select_artifact(items, name)
    if result["id"] != aid or result["digest"] != "sha256:" + digest:
        raise ValueError("explicit archive pin mismatch HOLD")
    return result

def full_page(payload, key):
    vals = payload[key]
    if payload["total_count"] != len(vals) or len(vals) > 100:
        raise ValueError("source page incomplete HOLD")
    return vals

def prepare(repo, branch):
    if (repo, branch) != (REPO, BRANCH):
        raise ValueError("repository/branch HOLD")
    def api(path):
        return json.loads(subprocess.check_output(["gh", "api", f"repos/{repo}/actions/{path}"], timeout=120))
    runs = {}
    for dest, (rid, name, aid, digest) in PINS.items():
        if rid not in runs:
            run = api(f"runs/{rid}")
            check_run(run, repo, branch)
            if run.get("id") != rid:
                raise ValueError("run identity HOLD")
            expected = "failure" if rid in (46444626586, 46594801227) else "success"
            if run.get("conclusion") != expected:
                raise ValueError("source conclusion HOLD")
            jobs = full_page(api(f"runs/{rid}/jobs?per_page=100"), "jobs")
            items = full_page(api(f"runs/{rid}/artifacts?per_page=100"), "artifacts")
            if rid == 46444626586:
                failed_training_job(jobs)
            elif rid == 46407523738:
                require_job(jobs, {"training-backfill-resume"})
            elif rid == 46597854731:
                require_job(jobs, {"training-strict-rebound-136h-37w"})
            else:
                require_job(jobs, {"training-warmup-chain"}, "Verify quote lineage and HOLD transitions")
            runs[rid] = (items, expected)
        select_pinned(runs[rid][0], name, aid, digest)
        subprocess.run([sys.executable, str(Path(__file__).with_name("verified_artifact.py")),
                        repo, str(aid), "sha256:"+digest, dest], check=True, timeout=180)

    parent = validate_checkpoint("old-training", "parent-warmup")
    latest = validate_checkpoint("old-training", "latest-warmup")
    source = json.loads(Path("latest-lineage/warmup-chain-lineage.json").read_text())
    if (source["status"] != "EXPLORATORY_ONLY" or source["training_artifact"] != 15373741262
        or source["parent_warmup_artifact"] != 15460323368 or source["old"] != parent or source["new"] != latest):
        raise ValueError("latest warmup lineage binding HOLD")
    quotes = compare_inventory(quote_inventory("parent-warmup"), quote_inventory("latest-warmup"))
    old_holds, new_holds = warmup_holds("parent-warmup"), warmup_holds("latest-warmup")
    holds = compare_holds(old_holds, new_holds)
    if quotes != {"preserved":74,"added":0} or source["quotes"] != quotes or holds != {"preserved":5,"added":1}:
        raise ValueError("warmup lineage change HOLD")
    if source["holds"] != dict(holds, recovery_compatible=[], retry_counter_advanced=[]):
        raise ValueError("recorded HOLD transition mismatch")
    if set(new_holds)-set(old_holds) != {"EURUSD|2024-02-28T23"}:
        raise ValueError("unexpected new HOLD")
    failure = new_holds["EURUSD|2024-02-28T23"]
    if (failure["failure"]["category"] != "DATA_VALIDATION"
        or failure["failure"]["retry_candidate"] is not False
        or failure["quality"]["minute_coverage"] != 58):
        raise ValueError("warmup failure identity HOLD")

    strict = audit("new-training")
    prior = json.loads(Path("strict-proof/strict-eligibility.json").read_text())
    if any(strict[key] != prior[key] for key in ("archive_restore","strict_eligible","strict_hold","rows")):
        raise ValueError("independent strict replay mismatch")
    if strict["archive_restore"] != {"reusable_uncertified":136,"prior_hold":14,"pending":210} or strict["strict_eligible"] != 135 or strict["strict_hold"] != 1:
        raise ValueError("strict target inventory HOLD")
    excluded = [r for r in strict["rows"] if not r["eligible"]]
    if len(excluded)!=1 or (excluded[0]["symbol"],excluded[0]["hour_utc"],excluded[0]["missing_minutes"]) != ("EURUSD","2024-05-17T01",[8]):
        raise ValueError("strict target exclusion HOLD")

    result = rebind("old-training","new-training","latest-warmup","rebound-warmup",123,136,37)
    if result["new_warmup"]["held"] != 6 or result["new_warmup"]["readiness"]["READY_UNCERTIFIED"] != 17 or result["warmup_files_preserved"] != 74:
        raise ValueError("rebind inventory HOLD")
    if warmup_holds("rebound-warmup") != new_holds:
        raise ValueError("HOLD lost during rebind")
    proof = dict(status="EXPLORATORY_ONLY", source_conclusions={str(k):v[1] for k,v in runs.items()},
        pins=PINS, strict_eligible=strict["strict_eligible"], excluded=excluded,
        warmup_parent_lineage=source, rebound=result, provider_acquisitions=0,
        note="Pinned failed source remains failure; no general admission exception, promotion, production write or OOS.")
    Path("pinned-rebind-proof.json").write_text(json.dumps(proof,indent=2,allow_nan=False)+"\n")
    print("PINNED_REBIND "+json.dumps({"strict_eligible":135,"warmup_pairs":37,"held":6,"ready":17,"provider_acquisitions":0,"source_conclusions":proof["source_conclusions"]}))

if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: pinned_warmup_rebind.py repo branch")
    prepare(*sys.argv[1:])
