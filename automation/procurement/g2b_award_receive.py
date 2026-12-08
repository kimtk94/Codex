"""Verified encrypted award artifact receiver. Explicit allowlist, no secrets in logs."""
import json,re,subprocess,sys,unittest
from pathlib import Path
from g2b_batch_receive import REPO,BRANCH,gh,get_json

WORKFLOWS={
    ".github/workflows/g2b-award-pilot.yml":"pilot",
    ".github/workflows/g2b-award-expansion.yml":"expansion",
    ".github/workflows/g2b-award-2026-tail.yml":"tail",
    ".github/workflows/g2b-award-wave-20261209.yml":"wave",
}
def artifact_for(mode,name):
    if mode=="pilot" and name=="award":return "g2b-award-pilot-encrypted"
    if mode=="tail" and name=="award":return "g2b-award-2026-tail-encrypted"
    if mode=="expansion":
        m=re.fullmatch(r"award \((s[12]), [A-Z0-9 ]+\)",name)
        if m:return "g2b-award-"+m[1]+"-encrypted"
    if mode=="wave":
        m=re.fullmatch(r"award-(a\d{2})",name)
        if m:return "g2b-award-wave-20261209-"+m[1]+"-encrypted"
    raise ValueError("unknown award job")
def digest(log):
    vals=set(re.findall(r"(?m)AWARD_PLAINTEXT_SHA256:\s*\n(?:[^\n]*?Z )?([0-9a-f]{64})\s*$",log))
    vals.update(re.findall(r"(?m)AWARD_PLAINTEXT_SHA256: ([0-9a-f]{64})\s*$",log))
    if len(vals)!=1:raise ValueError("missing or ambiguous award digest")
    return vals.pop()
def receive(run_id,work,key_dir,engine):
    m=get_json(f"repos/{REPO}/actions/runs/{run_id}")
    mode=WORKFLOWS.get(m.get("path","").split("@",1)[0])
    if not mode or m.get("head_branch")!=BRANCH or m.get("head_repository",{}).get("full_name")!=REPO or m.get("event")!="push":raise ValueError("untrusted award workflow")
    art=get_json(f"repos/{REPO}/actions/runs/{run_id}/artifacts?per_page=100")
    jobs=get_json(f"repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100")
    if art["total_count"]!=len(art["artifacts"]) or jobs["total_count"]!=len(jobs["jobs"]):raise ValueError("truncated listing")
    names={a["name"] for a in art["artifacts"] if not a["expired"] and a["size_in_bytes"]>0}
    result={"run_id":run_id,"imported":0,"pending":0,"blocked":0}
    for j in jobs["jobs"]:
        name=artifact_for(mode,j["name"])
        if j["status"]!="completed":result["pending"]+=1;continue
        uploads=[s for s in j.get("steps",[]) if "upload" in s["name"].lower()]
        upload_ok=any(s.get("conclusion")=="success" for s in uploads)
        metadata_lag=(j.get("conclusion")=="success" and len(uploads)==1 and uploads[0].get("conclusion") is None)
        if name not in names or not (upload_ok or metadata_lag):
            result["blocked"]+=1;result.setdefault("blocked_jobs",[]).append(j["name"]);continue
        h=digest(gh("api","--allow-escape-sequences",f"repos/{REPO}/actions/jobs/{j['id']}/logs"))
        d=work/"inbox"/str(run_id)/name;d.mkdir(parents=True,exist_ok=True);bundle=d/"award.cms"
        if not bundle.is_file():subprocess.run(["gh","run","download",str(run_id),"--repo",REPO,"--name",name,"--dir",str(d)],check=True)
        raw=subprocess.check_output([sys.executable,str(engine/"g2b_award.py"),"--bundle",str(bundle),"--sha256",h,"--key-dir",str(key_dir),"--notices",str(work/"analysis/notice_review.csv"),"--out",str(work/"awards")],encoding="utf-8")
        r=json.loads(raw)
        result["imported"]+=1;result["summary"]={k:r[k] for k in ("imports","lookup_jobs","complete_jobs","returned_award_rows")}
    return result
class Tests(unittest.TestCase):
    def test_artifacts(self):
        self.assertEqual(artifact_for("wave","award-a01"),"g2b-award-wave-20261209-a01-encrypted")
        with self.assertRaises(ValueError):artifact_for("wave","award-untrusted")
    def test_digest(self):
        h="a"*64
        self.assertEqual(digest("time AWARD_PLAINTEXT_SHA256: "+h),h)
        with self.assertRaises(ValueError):digest("AWARD_PLAINTEXT_SHA256: "+h+"\nAWARD_PLAINTEXT_SHA256: "+"b"*64)
if __name__=="__main__":unittest.main(verbosity=2)
