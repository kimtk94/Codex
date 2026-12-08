"""Conservative cumulative checkpoint audit. No downloads or pin writes."""
import argparse
import hashlib
import json
from pathlib import Path
from backfill_resume import validate_restore
from warmup_resume import validate_checkpoint
from backfill_plan import build_plan
from backfill_runner import transient_retry_count
from warmup_runner import warmup_retry_count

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

def compare_recoveries(old, new, old_quotes, new_quotes, eligible, pair_for):
    """Accept only structurally compatible recovery; not proof of a network retry."""
    preserved, recovered, advanced = 0, [], []
    for key, prior in sorted(old.items()):
        if key in new and new[key] == prior:
            preserved += 1
            continue
        count = eligible(key, prior)
        if count is None:
            raise ValueError("nonretryable HOLD changed")
        if key in new:
            # Allow only an exact retry-counter increment with otherwise identical record.
            expected = dict(prior, transient_retries=count+1)
            if new[key] != expected:
                raise ValueError("HOLD retry transition requires explicit audit")
            advanced.append(dict(key=key, prior=prior, current=new[key]))
            continue
        pair = pair_for(key)
        if (len(pair) != 2 or any(p in old_quotes or p not in new_quotes for p in pair)):
            raise ValueError("HOLD removed without new validated quote pair")
        recovered.append(dict(key=key, prior=prior,
                              quote_sha256={p:new_quotes[p] for p in pair}))
    return dict(preserved=preserved, added=len(set(new)-set(old)),
                recovery_compatible=recovered, retry_counter_advanced=advanced)

def training_recoveries(old_root, old, new, old_quotes, new_quotes):
    rows = {(r["symbol"],r["hour_utc"]):r for r in build_plan()["rows"]
            if r["split"]=="train"}
    def eligible(key, prior):
        row=rows.get((prior.get("symbol"),prior.get("hour_utc")))
        if row is None:
            return None
        return transient_retry_count(Path(old_root)/key,row)
    def pair(key):
        base=key.removesuffix(".hold.json")
        hour=Path(base).name
        return (base+"/"+hour+".csv",base+"/"+hour+".manifest.json")
    return compare_recoveries(old,new,old_quotes,new_quotes,eligible,pair)

def warmup_recoveries(old,new,old_quotes,new_quotes):
    def eligible(key, prior):
        return warmup_retry_count(prior,tuple(key.split("|")))
    def pair(key):
        symbol,hour=key.split("|")
        base="warmup-workspace/cache/"+symbol+"/"+hour+"/"+hour
        return (base+".csv",base+".manifest.json")
    return compare_recoveries(old,new,old_quotes,new_quotes,eligible,pair)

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
    ot,nt=quote_inventory(old_training),quote_inventory(new_training)
    ow,nw=quote_inventory(old_warmup),quote_inventory(new_warmup)
    return dict(status="LINEAGE_ONLY_NOT_CERTIFIED",
        training=dict(old=train_old,new=train_new,
            quotes=compare_inventory(ot,nt),
            holds=training_recoveries(old_training,training_holds(old_training),training_holds(new_training),ot,nt)),
        warmup=dict(old=warm_old,new=warm_new,
            quotes=compare_inventory(ow,nw),
            holds=warmup_recoveries(warmup_holds(old_warmup),warmup_holds(new_warmup),ow,nw)),
        note="Recovery-compatible transitions only; not proof of a retry event. Prior HOLD snapshots retained in report. No automatic pin writes, certification or trading.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("old_training","new_training","old_warmup","new_warmup","output"):
        p.add_argument(arg,type=Path)
    a=p.parse_args()
    report=audit(a.old_training,a.new_training,a.old_warmup,a.new_warmup)
    a.output.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print("CHECKPOINT_LINEAGE "+json.dumps(report,sort_keys=True))
