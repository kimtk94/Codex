"""Historical training-only archive metadata ledger; no price parsing or provider access."""
import json, hashlib, os, pathlib, re, subprocess, tempfile, zipfile, stat
from collections import defaultdict
ROOT=pathlib.Path(__file__).parent
PINS=json.loads((ROOT/"kalman-historical-ledger-pins.json").read_text())
CANDIDATES={("EURUSD","2024-06-19T08"),("EURUSD","2024-06-19T09"),("BTCUSD","2024-08-20T01"),("BTCUSD","2024-08-19T23"),("BTCUSD","2024-08-20T00")}
Q={("XAUUSD","2024-08-20T00"),("XAUUSD","2024-06-19T08")}
SYMBOLS={"EURUSD","USDJPY","XAUUSD","BTCUSD","ETHUSD"}
def require(ok,msg):
    if not ok: raise ValueError(msg)
def key(s,h):
    require(s in SYMBOLS and isinstance(h,str) and re.fullmatch(r"2024-\d\d-\d\dT\d\d",h[:13]),"TRAINING_KEY_HOLD")
    return s,h[:13]
def scan(p,pin):
    require(p.stat().st_size==pin["size"],"SIZE_HOLD")
    require("sha256:"+hashlib.sha256(p.read_bytes()).hexdigest()==pin["digest"],"SHA_HOLD")
    found=defaultdict(set)
    with zipfile.ZipFile(p) as z:
        infos=z.infolist()
        require(len(infos)<=5000 and sum(i.file_size for i in infos)<=512*1024*1024,"ARCHIVE_LIMIT")
        require(len(set(i.filename for i in infos))==len(infos),"DUPLICATE_PATH")
        for i in infos:
            q=pathlib.PurePosixPath(i.filename)
            require(not q.is_absolute() and ".." not in q.parts and "\\" not in i.filename and stat.S_IFMT(i.external_attr>>16) in (0,stat.S_IFREG,stat.S_IFDIR),"UNSAFE_PATH")
        require(z.testzip() is None,"CRC_HOLD")
        for n in z.namelist():
            if n.endswith(".manifest.json"):
                d=json.loads(z.read(n)); k=key(d["symbol"],d["hour"]); found[k].add("archived_quote")
            elif n.endswith(".hold.json"):
                # Historical failure identity is encoded in the training path.
                parts=n.split("/")
                require(len(parts)==3 and parts[0]=="train","HOLD_PATH")
                found[key(parts[1],parts[2].removesuffix(".hold.json"))].add("training_hold")
            elif n.endswith("/state.json"):
                d=json.loads(z.read(n))
                for k,v in d.get("holds",{}).items():
                    s,h=k.split("|")
                    found[key(s,h)].add("warmup_hold")
            elif n=="warmup-acquire.json":
                d=json.loads(z.read(n)); f=d.get("failure")
                if isinstance(f,dict): found[key(f["symbol"],f["hour_utc"])].add("warmup_failure")
            # Lineage archives are integrity checked but do not certify all attempts.
    return found
def main():
    require(os.environ["GITHUB_REPOSITORY"]=="kimtk94/Codex","REPOSITORY_HOLD")
    require(len(PINS)==75 and len({p["id"] for p in PINS})==75,"PIN_COUNT_HOLD")
    ledger=defaultdict(list); results=[]
    with tempfile.TemporaryDirectory() as td:
        p=pathlib.Path(td)/"artifact.zip"
        for pin in PINS:
            try:
                with p.open("wb") as f:
                    subprocess.run(["gh","api",f"repos/kimtk94/Codex/actions/artifacts/{pin['id']}/zip"],stdout=f,check=True,timeout=120)
                rows=scan(p,pin)
                for k,t in rows.items():ledger[k].append({"artifact_id":pin["id"],"types":sorted(t)})
                results.append({"id":pin["id"],"status":"VERIFIED","observed_keys":len(rows)})
            except Exception as exc:
                results.append({"id":pin["id"],"status":"HOLD","error_type":type(exc).__name__,"reason":str(exc)[:180] if isinstance(exc,ValueError) else "download_or_parse_failure"})
            finally:
                p.unlink(missing_ok=True)
    result={"status":"PARTIAL_HISTORICAL_LEDGER_NOT_AUTHORIZED",
            "archive_count":len(PINS),"verified":sum(x["status"]=="VERIFIED" for x in results),
            "archives":results,"observed_key_count":len(ledger),
            "candidate_evidence":[{"symbol":s,"hour_utc":h,"observations":ledger.get((s,h),[]),"status":"HOLD_HISTORY_NOT_CERTIFIED"} for s,h in sorted(CANDIDATES)],
            "observed_keys":[{"symbol":s,"hour_utc":h,"observations":v} for (s,h),v in sorted(ledger.items())],
            "quarantine":sorted(Q),"history_complete":False,"capture_authorized":False,"provider_calls":0,"new_ready":0,
            "limitations":["Only enumerated original-branch training archive families; no full logs, other branches or unrecorded attempts.","Lineage ZIPs checked for integrity, not treated as complete attempt ledgers.","No price values or OOS data parsed; no new collection or strategy validation."]}
    pathlib.Path("historical-ledger-report.json").write_text(json.dumps(result,indent=2)+"\n")
    if result["verified"]!=len(PINS):raise SystemExit("partial archive audit HOLD")
if __name__=="__main__":main()
