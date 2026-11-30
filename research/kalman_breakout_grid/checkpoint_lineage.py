"""Conservative cumulative checkpoint audit. No downloads or pin writes."""
import argparse
import hashlib
import json
from pathlib import Path
from backfill_resume import validate_restore
from warmup_resume import validate_checkpoint

def quote_inventory(root):
    root=Path(root)
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()
            and (p.name.endswith(".csv") or p.name.endswith(".manifest.json"))}

def compare_inventory(old, new):
    if not old:
        raise ValueError("empty baseline inventory")
    missing=sorted(set(old)-set(new))
    changed=sorted(k for k in old.keys() & new.keys() if old[k]!=new[k])
    if missing or changed:
        raise ValueError("quote lineage HOLD: missing=%d changed=%d" % (len(missing),len(changed)))
    return dict(preserved=len(old),added=len(set(new)-set(old)))

def compare_holds(old,new):
    # Conservative: changed or removed HOLDs need a separate recovery audit.
    # Never implicitly clear a quality failure or reset a retry counter.
    if any(k not in new or new[k]!=v for k,v in old.items()):
        raise ValueError("HOLD history changed; explicit recovery audit required")
    return dict(preserved=len(old),added=len(set(new)-set(old)))

def training_holds(root):
    root=Path(root)
    return {str(p.relative_to(root)):json.loads(p.read_text())
            for p in root.rglob("*.hold.json")}

def warmup_holds(root):
    return json.loads((Path(root)/"warmup-workspace"/"state.json").read_text())["holds"]

def audit(old_training,new_training,old_warmup,new_warmup):
    old_training,new_training,old_warmup,new_warmup=map(Path,
        (old_training,new_training,old_warmup,new_warmup))
    roots=[p.resolve() for p in (old_training,new_training,old_warmup,new_warmup)]
    if len(set(roots))!=4 or any(a in b.parents for a in roots for b in roots if a!=b):
        raise ValueError("independent archive roots required")
    train_old=validate_restore(old_training)
    train_new=validate_restore(new_training)
    warm_old=validate_checkpoint(old_training,old_warmup)
    warm_new=validate_checkpoint(new_training,new_warmup)
    return dict(status="LINEAGE_ONLY_NOT_CERTIFIED",
        training=dict(old=train_old,new=train_new,
            quotes=compare_inventory(quote_inventory(old_training),quote_inventory(new_training)),
            holds=compare_holds(training_holds(old_training),training_holds(new_training))),
        warmup=dict(old=warm_old,new=warm_new,
            quotes=compare_inventory(quote_inventory(old_warmup),quote_inventory(new_warmup)),
            holds=compare_holds(warmup_holds(old_warmup),warmup_holds(new_warmup))),
        note="Unchanged or additive HOLDs only. No automatic pin writes, certification or trading.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("old_training","new_training","old_warmup","new_warmup","output"):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    report=audit(a.old_training,a.new_training,a.old_warmup,a.new_warmup)
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print("CHECKPOINT_LINEAGE "+json.dumps(report,sort_keys=True))
