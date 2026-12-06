"""Read-only verification of a pinned synthetic demo bundle."""
import hashlib
import json
import re
from pathlib import Path
from engine import require

VERSION="0.1.0"
METHODS=("ora","legacy_prerank","tie_block","signed_regulator")
INPUTS={"genes.tsv","metadata.json","gene_sets.json","regulons.json"}
MAX_BYTES=2*1024*1024
HEX=re.compile(r"[a-f0-9]{64}")

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def read(path):
    require(path.is_file() and not path.is_symlink(),"not a regular bundle file")
    with path.open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    require(len(raw)<=MAX_BYTES,"file too large")
    return raw

def parse(raw):
    def pairs(items):
        d={}
        for k,v in items:
            require(k not in d,"duplicate JSON key")
            d[k]=v
        return d
    def reject(x):
        raise ValueError("nonfinite JSON")
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=reject)

def verify(directory,expected_manifest_sha256):
    require(isinstance(expected_manifest_sha256,str) and HEX.fullmatch(expected_manifest_sha256),"trusted manifest hash required")
    root=Path(directory)
    require(root.is_dir() and not root.is_symlink(),"invalid bundle directory")
    raw=read(root/"manifest.json")
    require(digest(raw)==expected_manifest_sha256,"manifest digest mismatch")
    m=parse(raw)
    require(m.get("status")=="PASS" and m.get("data_class")=="PROJECT_AUTHORED_SYNTHETIC_ONLY"
            and m.get("scientific_validation")=="NOT_PERFORMED" and m.get("external_ingestion") is False
            and m.get("authorization")=="BUILT_IN_PROJECT_FIXTURES_ONLY","invalid synthetic manifest")
    scenario=m.get("scenario")
    require(scenario in ("base","reversed","ties"),"invalid scenario")
    files=INPUTS|{"results.json","ora.tsv","tie_block.tsv","signed_regulator.tsv"}
    if scenario!="ties":files.add("legacy_prerank.tsv")
    require(set(m["output_sha256"])==files and set(m["input_sha256"])==INPUTS,"invalid file declaration")
    require({x.name for x in root.iterdir()}==files|{"manifest.json"},"missing or unexpected files")
    payload={}
    for name in sorted(files):
        b=read(root/name)
        require(digest(b)==m["output_sha256"][name],"output mismatch: "+name)
        if name in INPUTS: require(digest(b)==m["input_sha256"][name],"input mismatch: "+name)
        payload[name]=b
    z=parse(payload["results.json"])
    require(z.get("scenario")==scenario and z.get("data_class")==m["data_class"]
            and z.get("scientific_validation")=="NOT_PERFORMED","result identity mismatch")
    require(set(m["row_counts"])==set(METHODS),"missing method")
    for method in METHODS:
        require(isinstance(z[method]["rows"],list) and len(z[method]["rows"])==m["row_counts"][method],"row count mismatch")
    if scenario=="ties":
        require(z["legacy_prerank"].get("status")=="NOT_TESTED" and not z["legacy_prerank"]["rows"],"invalid skipped method")
    return m,payload

def pinned_hash(scenario):
    """Read trusted project evidence, not a manifest supplied by an arbitrary caller."""
    path=Path(__file__).with_name("evidence")/"synthetic_pipeline_validation_2026-12-07.json"
    matches=[r["manifest_sha256"] for r in parse(read(path))["scenarios"] if r["name"]==scenario]
    require(len(matches)==1,"unknown pinned scenario")
    return matches[0]
