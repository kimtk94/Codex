"""Paired training-only direction ablation on frozen 120-minute Cost+ADX.
Not a new fitted Kalman model. No validation/OOS, provider or trading access.
"""
import json
import math
from pathlib import Path
from baseline import Tick, Config, simulate
from adaptive_pilot import prior_atr, COST_PROFILES
from indicator_gate import prior_features, passes
from cost_gate import ratio, DESIGN_FEE, DESIGN_SLIP
from regime_features import prior_features as regime_prior
from directional_grid import direction
from warmup_readiness import split_block, timestamp, read_pair, report
from warmup_resume import validate_checkpoint
from warmup_plan import build_warmup_plan
from warmup_sensitivity import path_summary
from training_eligibility import audit, strict_quality

MODELS=("both","kalman_sign")
RULE="cost2_adx"

def canonical(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)

def evaluate(parts,hour):
    history,target=split_block(parts,hour)
    start=timestamp(hour)
    base=(target[0].bid+target[0].ask)/2
    def norm(seq):
        return [Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in seq]
    hist,scored=norm(history),norm(target)
    features=prior_features(hist+scored)
    atr=prior_atr(hist+scored)
    # Use raw prices for exact parity with the archived Kalman diagnostic.
    regime=regime_prior(list(history)+list(target))
    minutes={int(t.ts//60) for t in scored}
    if len(minutes)!=60 or not minutes<=set(features)&set(atr)&set(regime):
        raise ValueError("common causal coverage HOLD")
    sides={m:direction("kalman_sign",regime[m]) for m in minutes}
    slopes={m:regime[m]["kalman_slope_bps"] for m in minutes}
    out=[]
    for fee,slip in COST_PROFILES:
        cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
        def step_at(t):
            m=int(t.ts//60)
            spread=t.ask-t.bid
            if not passes(RULE,features[m],ratio(atr[m],spread,DESIGN_FEE,DESIGN_SLIP)):
                return None
            return max(.25,atr[m],4*spread,8*(DESIGN_FEE+DESIGN_SLIP))
        def side_at(t):
            return sides[int(t.ts//60)]
        for model in MODELS:
            trace=[]
            v=simulate(scored,cfg,step_at=step_at,trace=trace.append,
                       direction_at=side_at if model=="kalman_sign" else None)
            path=path_summary(trace,v)
            if v["ticks"]!=len(scored) or any(b["start"]<start or b["end"]>=start+3600 for b in path["baskets"]):
                raise ValueError("score boundary HOLD")
            if model=="kalman_sign":
                for b in path["baskets"]:
                    side=side_at(Tick(b["start"],1.,1.))
                    if side==0 or any(s!=side for s,_ in b["fills"]):
                        raise ValueError("placement direction leakage HOLD")
            out.append(dict(model=model,fee=fee,slip=slip,pnl=v["net_pnl"],fills=v["fills"],
                placements=v["placements"],filled_baskets=sum(bool(b["fills"]) for b in path["baskets"]),
                timeout_baskets=sum(bool(b["fills"]) and b["reason"]=="timeout" for b in path["baskets"]),
                path=path,mdd=v["max_drawdown"],status="TRADED" if v["fills"] else "NO_FILL" if v["placements"] else "NO_PLACEMENT"))
    return dict(scored_ticks=len(scored),scored_minutes=len(minutes),slopes=slopes,scenarios=out)

def aggregate(rows):
    out=[]
    for fee,slip in COST_PROFILES:
        for model in MODELS:
            vs=[next(v for v in r["result"]["scenarios"] if (v["model"],v["fee"],v["slip"])==(model,fee,slip)) for r in rows]
            pnl=sum(v["pnl"] for v in vs)
            fills=sum(v["fills"] for v in vs)
            out.append(dict(model=model,fee=fee,slip=slip,blocks=len(vs),pnl=pnl,
                fills=fills,filled_baskets=sum(v["filled_baskets"] for v in vs),
                placements=sum(v["placements"] for v in vs),timeout_baskets=sum(v["timeout_baskets"] for v in vs),
                traded_dates=len({r["hour_utc"][:10] for r,v in zip(rows,vs) if v["fills"]}),
                traded_blocks=sum(v["fills"]>0 for v in vs),
                gross=sum(v["path"]["gross_mid"] for v in vs),
                spread=sum(v["path"]["spread"] for v in vs),fee_total=sum(v["path"]["fee"] for v in vs),
                slippage=sum(v["path"]["slippage"] for v in vs)))
    return out

def archive(training,warmup,prior):
    t,w=Path(training),Path(warmup)
    strict=audit(t)
    wc=validate_checkpoint(t,w)
    if strict["strict_eligible"]!=135 or wc["warmup_pairs"]!=39 or wc["held"]!=6:
        raise ValueError("frozen inventory HOLD")
    cache=w/"warmup-workspace"/"cache"
    ready=report(t,cache)
    expected={(r["symbol"],r["hour_utc"]):r for r in prior["rows"]}
    if len(expected)!=18 or prior["status"]!="EXPLORATORY_ONLY" or prior["readiness"]!=ready["counts"]:
        raise ValueError("prior replay identity HOLD")
    plans={(r["symbol"],r["hour_utc"]):r for r in build_warmup_plan()["blocks"]}
    rows=[]
    for row in ready["rows"]:
        if row["status"]!="READY_UNCERTIFIED":
            continue
        key=(row["symbol"],row["hour_utc"])
        if key not in expected:
            raise ValueError("unknown ready block")
        b=plans[key]
        hours=[*b["warmup_hours_utc"],b["hour_utc"]]
        parts=[read_pair(cache,dict(b,hour_utc=h)) for h in hours[:2]]+[read_pair(t/"train",b)]
        if not all(strict_quality(p,timestamp(h))["eligible"] for p,h in zip(parts,hours)):
            raise ValueError("strict block HOLD")
        result=evaluate(parts,b["hour_utc"])
        old=expected[key]["result"]
        slopes={x["minute"]:x["kalman_slope_bps"] for x in old["kalman_warmup"]["snapshots"]["120"]}
        if result["slopes"]!=slopes or result["scored_ticks"]!=old["scored_ticks"]:
            raise ValueError("causal feature parity HOLD")
        for v in result["scenarios"]:
            if v["model"]!="both":
                continue
            ref=next(x for x in old["scenarios"] if (x["length"],x["rule"],x["fee"],x["slip"])==(120,RULE,v["fee"],v["slip"]))
            if any(canonical(v[k])!=canonical(ref[k]) for k in ("pnl","fills","placements","path","status")):
                raise ValueError("frozen control parity HOLD")
        rows.append(dict(symbol=key[0],hour_utc=key[1],result=result))
    if {(r["symbol"],r["hour_utc"]) for r in rows}!=set(expected) or len(rows)!=18:
        raise ValueError("complete paired inventory HOLD")
    return dict(status="EXPLORATORY_ONLY",rows=rows,summary=aggregate(rows),
        by_symbol={s:aggregate([r for r in rows if r["symbol"]==s]) for s in sorted({r["symbol"] for r in rows})},
        note="One predeclared direction ablation. Existing ADX and cost gate, spacing, exits and costs unchanged. Fixed Q/R, completed bars; direction frozen at placement. Training-selected hypothesis, no OOS or promotion.")

if __name__=="__main__":
    prior=json.loads(Path("prior-replay/strict-replay-39w.json").read_text())
    result=archive("new-training","recovered-warmup",prior)
    Path("kalman-direction-paired.json").write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("KALMAN_DIRECTION_PAIRED "+json.dumps(result["summary"],allow_nan=False))
