"""Training-only initialization sensitivity on identical scored hours."""
import argparse
import json
import math
from pathlib import Path
from baseline import Tick, Config, simulate
from indicator_gate import prior_features, passes, RULES
from adaptive_pilot import prior_atr, COST_PROFILES
from cost_gate import ratio, DESIGN_FEE, DESIGN_SLIP
from warmup_readiness import split_block, timestamp, report, read_pair
from warmup_plan import build_warmup_plan
from warmup_resume import validate_checkpoint

LENGTHS = (34,60,120)
FEATURES = ("macd","hist","rsi","adx")

def evaluate(parts, hour):
    history, target = split_block(parts,hour)
    start = timestamp(hour)
    # Common scale known at the first target quote, never future prices.
    base = (target[0].bid+target[0].ask)/2
    def norm(seq):
        return [Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in seq]
    hist, scored = norm(history), norm(target)
    first = {}
    for t in scored:
        first.setdefault(int(t.ts//60),t)
    atr = prior_atr(hist+scored)
    snapshots, scenarios = {}, []
    for length in LENGTHS:
        context = [t for t in hist if t.ts >= start-length*60]
        feats = prior_features(context+scored)
        if not set(first)<=set(feats) or not set(first)<=set(atr):
            raise ValueError("unequal opportunity HOLD")
        rows=[]
        for m,t in sorted(first.items()):
            f=feats[m]
            cost=ratio(atr[m],t.ask-t.bid,DESIGN_FEE,DESIGN_SLIP)
            rows.append(dict(minute=m,features=f,gates={rule:passes(rule,f,cost) for rule in RULES}))
        snapshots[length]=rows
        for fee,slip in COST_PROFILES:
            for rule in RULES:
                cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
                def step_at(t):
                    m=int(t.ts//60)
                    spread=t.ask-t.bid
                    if not passes(rule,feats[m],ratio(atr[m],spread,DESIGN_FEE,DESIGN_SLIP)):
                        return None
                    return max(.25,atr[m],4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
                v=simulate(scored,cfg,step_at=step_at)
                if v["ticks"]!=len(scored) or v["fills"]!=sum(b["fills"] for b in v["baskets"]):
                    raise ValueError("score accounting HOLD")
                if any(b["start"]<start or b["end"]>=start+3600 for b in v["baskets"]):
                    raise ValueError("warmup trading leakage")
                scenarios.append(dict(length=length,rule=rule,fee=fee,slip=slip,pnl=v["net_pnl"],
                    fills=v["fills"],placements=v["placements"],status="TRADED" if v["fills"] else "NO_FILL" if v["placements"] else "NO_PLACEMENT"))
    comparisons=[]
    for a,b in ((34,60),(34,120),(60,120)):
        pairs=list(zip(snapshots[a],snapshots[b]))
        comparisons.append(dict(a=a,b=b,minutes=len(pairs),
            mean_abs_delta={k:sum(abs(x["features"][k]-y["features"][k]) for x,y in pairs)/len(pairs) for k in FEATURES},
            gate_disagreements={r:sum(x["gates"][r]!=y["gates"][r] for x,y in pairs) for r in RULES}))
    return dict(scored_ticks=len(scored),scored_minutes=len(first),snapshots=snapshots,comparisons=comparisons,scenarios=scenarios)

def fixture(kind):
    hour="2024-01-10T10"
    start=timestamp(hour)-7200
    parts=[[],[],[]]
    for i in range(180):
        if kind=="flat":
            mid=100.
        elif kind=="reversal":
            mid=100.+.035*min(i,100)-.05*max(i-100,0)+.09*math.sin(i/3)
        elif kind=="oscillation":
            mid=100.+.3*math.sin(i/6)+.1*math.sin(i/2)
        else:
            raise ValueError("unknown fixture")
        for j in (0,20,40):
            v=mid+(0 if kind=="flat" else .008*math.sin(j+i))
            parts[i//60].append(Tick(start+i*60+j,v-.005,v+.005))
    return parts,hour

def synthetic():
    return dict(status="SYNTHETIC_ONLY",cases={k:evaluate(*fixture(k)) for k in ("flat","reversal","oscillation")})

def archive(training,bundle):
    validate_checkpoint(training,bundle)
    training,bundle=Path(training),Path(bundle)
    cache=bundle/"warmup-workspace"/"cache"
    ready=report(training,cache)
    blocks={(b["symbol"],b["hour_utc"]):b for b in build_warmup_plan()["blocks"]}
    out=[]
    for row in ready["rows"]:
        if row["status"]!="READY_UNCERTIFIED":
            continue
        b=blocks[(row["symbol"],row["hour_utc"])]
        parts=[read_pair(cache,dict(b,hour_utc=h)) for h in b["warmup_hours_utc"]]
        parts.append(read_pair(training/"train",b))
        out.append(dict(symbol=b["symbol"],hour_utc=b["hour_utc"],result=evaluate(parts,b["hour_utc"])))
    return dict(status="EXPLORATORY_ONLY" if out else "HOLD_NO_COMPLETE_BLOCKS",readiness=ready["counts"],rows=out)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    p.add_argument("--training",type=Path)
    p.add_argument("--bundle",type=Path)
    a=p.parse_args()
    if bool(a.training)!=bool(a.bundle):
        p.error("both archive inputs required")
    result=archive(a.training,a.bundle) if a.training else synthetic()
    a.out.write_text(json.dumps(result,allow_nan=False,indent=2)+"\n")
    if a.training:
        print("WARMUP_SENSITIVITY "+json.dumps(dict(status=result["status"],readiness=result["readiness"],blocks=len(result["rows"]))))
    else:
        print("SYNTHETIC_SENSITIVITY "+json.dumps({k:v["comparisons"] for k,v in result["cases"].items()}))
