"""Receive encrypted G2B artifacts from explicitly trusted GitHub workflow runs.
Run on TH PC only; never print credentials, plaintext rows, or private keys.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = "kimtk94/Codex"
BRANCH = "feature/g2b-procurement-engine-20261208"
WORKFLOWS = {
    ".github/workflows/g2b-procurement-first-batch.yml": "first",
    ".github/workflows/g2b-procurement-2026-backfill.yml": "2026",
    ".github/workflows/g2b-procurement-coverage-probe.yml": "probe",
    ".github/workflows/g2b-procurement-2025-pilot.yml": "2025-pilot",
    ".github/workflows/g2b-procurement-2025-nov.yml": "2025-nov",
    ".github/workflows/g2b-procurement-wave-20261208.yml": "wave-20261208",
    ".github/workflows/g2b-procurement-wave-20261209.yml": "wave-20261209",
    ".github/workflows/g2b-procurement-wave-20261209b.yml": "wave-20261209b",
    ".github/workflows/g2b-procurement-exact-canary-20261209.yml": "exact-canary-20261209",
}
SHA = re.compile(r"^[0-9a-f]{64}$")

def gh(*args):
    return subprocess.check_output(["gh", *args], encoding="utf-8", errors="strict")

def get_json(endpoint):
    return json.loads(gh("api", endpoint))

def artifact_for(mode, name):
    if mode == "first" and name == "collect":
        return "g2b-first-batch-encrypted"
    if mode == "2026":
        m = re.fullmatch(r"collect \((q1|q2|q3|q4-to-nov), [0-9-]+, [0-9-]+, [0-9]+\)", name)
        if m:
            return "g2b-2026-"+m.group(1)+"-encrypted"
    if mode == "2025-pilot" and re.fullmatch(r"collect \(dec, 2025-12-01, 2025-12-31, 100\)", name):
        return "g2b-2025-dec-encrypted"
    if mode == "2025-nov":
        m = re.fullmatch(r"collect \((nov17|nov24), 2025-11-(17|24), 2025-11-(23|30), 25\)", name)
        if m:
            return "g2b-2025-"+m.group(1)+"-encrypted"
    if mode == "wave-20261208":
        m = re.fullmatch(r"collect-(hist0[12]|ext0[1-4]|goods0[12])", name)
        if m:
            return "g2b-wave-20261208-"+m.group(1)+"-encrypted"
    if mode == "wave-20261209":
        m = re.fullmatch(r"collect-(canary|hist-(?:nov|oct|sep|aug|jul|jun)|ext-0[1-4]|goods-0[12]|recent-(?:base|ext))", name)
        if m:
            return "g2b-wave-20261209-"+m.group(1)+"-encrypted"
    if mode == "wave-20261209b":
        m = re.fullmatch(r"collect-(hist-(?:mar|apr|may)[12]|ext-0[1-4])", name)
        if m:
            return "g2b-wave-20261209b-"+m.group(1)+"-encrypted"
    if mode == "exact-canary-20261209" and name == "collect-exact-canary":
        return "g2b-exact-canary-20261209-encrypted"
    if mode == "probe" and name == "collect":
        return "g2b-coverage-probe-encrypted"
    raise ValueError("unexpected job identity")

def digest_from_log(log):
    # Only a full, exact SHA line or explicitly labelled plaintext hash is accepted.
    candidates = set()
    for line in log.splitlines():
        val = line.rsplit("Z ",1)[-1].strip()
        if val.startswith("PLAINTEXT_SHA256: "):
            val = val.split(": ",1)[1]
        if SHA.fullmatch(val):
            candidates.add(val)
    if len(candidates) != 1:
        raise ValueError("missing or ambiguous plaintext digest")
    return candidates.pop()

def receive(run_id, root, key_dir, engine):
    meta = get_json(f"repos/{REPO}/actions/runs/{run_id}")
    mode = WORKFLOWS.get(meta.get("path","").split("@",1)[0])
    if not mode or meta.get("head_branch") != BRANCH or meta.get("head_repository",{}).get("full_name") != REPO:
        raise ValueError("run is not from an allowlisted workflow and repository branch")
    # Restrict to locally initiated push runs, not PRs or forks.
    if meta.get("event") != "push":
        raise ValueError("unexpected workflow event")
    ap = get_json(f"repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100")
    jp = get_json(f"repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100")
    if ap["total_count"]!=len(ap["artifacts"]) or jp["total_count"]!=len(jp["jobs"]):raise ValueError("truncated listing")
    names = {a["name"] for a in ap["artifacts"] if not a["expired"] and a["size_in_bytes"]>0}
    jobs = jp["jobs"]
    result = {"run_id":run_id,"status":meta["status"],"imported":0,"already_imported":0,"pending":0,"blocked":0}
    for job in jobs:
        if mode in ("wave-20261209b","exact-canary-20261209") and job["name"]=="quota-check":
            if job["status"]!="completed":result["pending"]+=1
            elif job["conclusion"]!="success":result["blocked"]+=1
            continue
        artifact = artifact_for(mode,job["name"])
        if job["status"] != "completed":
            result["pending"] += 1
            continue
        uploads=[s for s in job.get("steps",[]) if "upload" in s["name"].lower()]
        upload_ok=any(s.get("conclusion")=="success" for s in uploads)
        # GitHub sometimes returns stale step metadata for an otherwise successful job.
        # Only accept a known artifact from that completed job, with no explicit upload failure;
        # the digest and decrypted SQLite are still independently verified below.
        metadata_lag=(job.get("conclusion")=="success" and len(uploads)==1 and uploads[0].get("conclusion") is None)
        if not (upload_ok or metadata_lag) or artifact not in names:
            result["blocked"] += 1
            result.setdefault("blocked_jobs",[]).append(job["name"])
            continue
        # A failed collector can still yield a valid partial archive. Keep job statuses.
        log = gh("api","--allow-escape-sequences","repos/{}/actions/jobs/{}/logs".format(REPO, job["id"]))
        digest = digest_from_log(log)
        inbox = root/"inbox"/str(run_id)/artifact
        inbox.mkdir(parents=True,exist_ok=True)
        bundle = inbox/"g2b-batch.cms"
        if not bundle.is_file():
            subprocess.run(["gh","run","download",str(run_id),"--repo",REPO,"--name",artifact,"--dir",str(inbox)],check=True)
        if not bundle.is_file():
            raise ValueError("missing encrypted bundle")
        raw = subprocess.check_output([sys.executable,str(engine/"g2b_import.py"),"--bundle",str(bundle),
            "--sha256",digest,"--key-dir",str(key_dir),"--run-id",str(run_id),
            "--db",str(root/"data"/"procurement.sqlite"),"--export",str(root/"data"/"candidates.csv")],
            encoding="utf-8")
        info = json.loads(raw)
        result["imported" if info["new_import"] else "already_imported"] += 1
        result["database"] = info
    return result

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id",type=int,nargs="+")
    parser.add_argument("--root",type=Path,required=True,help="Fresh verified Drive working directory")
    parser.add_argument("--key-dir",type=Path,required=True)
    args=parser.parse_args()
    engine=Path(__file__).resolve().parent
    key_dir=args.key_dir
    if not (args.root/"MANIFEST.json").is_file():
        parser.error("working directory must be restored from a Drive snapshot")
    for run in args.run_id:
        print(json.dumps(receive(run,args.root,key_dir,engine),ensure_ascii=True))

if __name__ == "__main__":
    main()
