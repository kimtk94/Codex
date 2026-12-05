"""Frozen training-only replay of the exact recovered 39h warmup checkpoint."""
import json
from pathlib import Path
from warmup_resume import validate_checkpoint
from warmup_readiness import report, read_pair, timestamp
from warmup_plan import build_warmup_plan
from training_eligibility import audit, strict_quality
from checkpoint_lineage import quote_inventory, compare_inventory, warmup_holds, warmup_recoveries
from warmup_sensitivity import archive, LENGTHS, RULES, COST_PROFILES, EXIT_LATENCIES_MS, LATENCY_RULES

def read(path):
    return json.loads(Path(path).read_text())

def write(path, data):
    Path(path).write_text(json.dumps(data,indent=2,allow_nan=False)+"\n")

def canonical(row):
    return json.dumps(json.loads(json.dumps(row,allow_nan=False)),sort_keys=True,separators=(",",":"),allow_nan=False)

def main():
    t=Path("new-training")
    w=Path("recovered-warmup")
    o=Path("old-warmup")
    cache=w/"warmup-workspace"/"cache"
    old,new=validate_checkpoint(t,o),validate_checkpoint(t,w)
    source=read("recovery-lineage/warmup-chain-lineage.json")
    if source["status"]!="EXPLORATORY_ONLY" or source["training_artifact"]!=15390852768 or source["parent_warmup_artifact"]!=15462992770 or source["old"]!=old or source["new"]!=new:
        raise ValueError("recovery source binding HOLD")
    oq,nq=quote_inventory(o),quote_inventory(w)
    if compare_inventory(oq,nq)!=source["quotes"] or source["quotes"]!={"preserved":74,"added":4}:
        raise ValueError("quote preservation HOLD")
    h=warmup_recoveries(warmup_holds(o),warmup_holds(w),oq,nq)
    if h!=source["holds"] or h["preserved"]!=6 or h["added"]!=0 or len(h["recovery_compatible"])!=1 or h["recovery_compatible"][0]["key"]!="USDJPY|2024-05-16T23":
        raise ValueError("recovery preservation HOLD")
    if new["warmup_pairs"]!=39 or new["held"]!=6 or new["readiness"]["READY_UNCERTIFIED"]!=18:
        raise ValueError("warmup inventory HOLD")
    strict=audit(t)
    prior_strict=read("prior-replay/strict-eligibility.json")
    if strict["strict_eligible"]!=135 or any(strict[k]!=prior_strict[k] for k in ("archive_restore","strict_eligible","strict_hold","rows")):
        raise ValueError("training admission HOLD")
    readiness=report(t,cache)
    ready={(r["symbol"],r["hour_utc"]) for r in readiness["rows"] if r["status"]=="READY_UNCERTIFIED"}
    if len(ready)!=18:
        raise ValueError("ready inventory HOLD")
    for b in build_warmup_plan()["blocks"]:
        if (b["symbol"],b["hour_utc"]) not in ready:
            continue
        for hour in b["warmup_hours_utc"]:
            if not strict_quality(read_pair(cache,dict(b,hour_utc=hour)),timestamp(hour))["eligible"]:
                raise ValueError("strict warmup HOLD")
        if not strict_quality(read_pair(t/"train",b),timestamp(b["hour_utc"]))["eligible"]:
            raise ValueError("strict target HOLD")
    result=archive(t,w,latency_rules=(*LATENCY_RULES,"cost2_adx"))
    additional=[]
    for row in result["rows"]:
        data=row["result"]
        extra=[x for x in data["exit_latency"] if x["rule"]=="cost2_adx"]
        expected={(fee,slip,delay) for fee,slip in COST_PROFILES for delay in EXIT_LATENCIES_MS}
        if len(extra)!=len(expected) or {(x["fee"],x["slip"],x["delay_ms"]) for x in extra}!=expected:
            raise ValueError("latency inventory HOLD")
        for x in extra:
            if x["delay_ms"]==0:
                ref=next(y for y in data["scenarios"] if y["length"]==120 and y["rule"]=="cost2_adx" and y["fee"]==x["fee"] and y["slip"]==x["slip"])
                if not x["same_path"] or x["delta_pnl"]!=0 or x["pnl"]!=ref["pnl"] or x["path"]!=ref["path"]:
                    raise ValueError("latency parity HOLD")
        additional.append(dict(symbol=row["symbol"],hour_utc=row["hour_utc"],rows=extra))
        data["exit_latency"]=[x for x in data["exit_latency"] if x["rule"] in LATENCY_RULES]
    rows=result["rows"]
    if result["status"]!="EXPLORATORY_ONLY" or result["readiness"]!=readiness["counts"] or len(rows)!=len(ready) or {(r["symbol"],r["hour_utc"]) for r in rows}!=ready:
        raise ValueError("replay identity HOLD")
    if any(r["result"]["scored_minutes"]!=60 or len(r["result"]["scenarios"])!=len(LENGTHS)*len(RULES)*len(COST_PROFILES) or len(r["result"]["exit_latency"])!=len(EXIT_LATENCIES_MS)*len(LATENCY_RULES)*len(COST_PROFILES) for r in rows):
        raise ValueError("scenario inventory HOLD")
    oldrows={(r["symbol"],r["hour_utc"]):r for r in read("prior-replay/strict-rebound-sensitivity.json")["rows"]}
    newrows={(r["symbol"],r["hour_utc"]):r for r in rows}
    added=sorted(newrows.keys()-oldrows.keys())
    if len(oldrows)!=17 or len(newrows)!=18 or not oldrows.keys()<=newrows.keys() or added!=[("USDJPY","2024-05-17T01")]:
        raise ValueError("increment identity HOLD")
    if any(canonical(newrows[k])!=canonical(v) for k,v in oldrows.items()):
        raise ValueError("prior replay result changed HOLD")
    ol={(r["symbol"],r["hour_utc"]):r for r in read("prior-replay/cost-adx-exit-latency.json")["rows"]}
    nl={(r["symbol"],r["hour_utc"]):r for r in additional}
    if set(ol)!=set(oldrows) or set(nl)!=set(newrows) or any(canonical(nl[k])!=canonical(v) for k,v in ol.items()):
        raise ValueError("prior latency result changed HOLD")
    comparison=dict(status="TRAINING_ONLY",prior_blocks=17,current_blocks=18,preserved=17,preserved_latency=17,added=added,added_rows=[newrows[k] for k in added])
    write("strict-replay-39w.json",result)
    write("strict-replay-39w-increment.json",comparison)
    write("cost-adx-exit-latency-39w.json",dict(status="TRAINING_EXIT_ONLY",rows=additional))
    print("RECOVERED_REPLAY "+json.dumps({"blocks":18,"preserved":17,"added":added,"scored_ticks":sum(r["result"]["scored_ticks"] for r in rows),"status":"EXPLORATORY_ONLY"}))

if __name__=="__main__":
    main()
