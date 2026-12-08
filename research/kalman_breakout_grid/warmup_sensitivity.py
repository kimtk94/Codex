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
EXIT_LATENCIES_MS = (0,50,100,250,500,1000)
LATENCY_RULES = ("control","macd")

KALMAN_FIELDS = ("kalman_slope_bps","kalman_innovation_bps","kalman_posterior_var_bp2")

def kalman_warmup_comparison(history, target, start):
    """Fixed-Q/R descriptive comparison on identical causal target minutes."""
    # Lazy import: regime_features imports this module's synthetic fixture.
    from regime_features import prior_features as regime_prior
    minutes = sorted({int(t.ts//60) for t in target})
    snapshots = {}
    for length in LENGTHS:
        context = [t for t in history if t.ts >= start-length*60]
        f = regime_prior(context+list(target))
        if not set(minutes) <= set(f):
            raise ValueError("Kalman warmup coverage HOLD")
        rows = [dict(minute=m, **{k:f[m][k] for k in KALMAN_FIELDS}) for m in minutes]
        if any(not math.isfinite(r[k]) for r in rows for k in KALMAN_FIELDS):
            raise ValueError("nonfinite Kalman diagnostic HOLD")
        snapshots[length] = rows
    def sign(x):
        return (x>0)-(x<0)
    comparisons = []
    for a,b in ((34,60),(34,120),(60,120)):
        pairs = list(zip(snapshots[a],snapshots[b]))
        comparisons.append(dict(a=a,b=b,minutes=len(pairs),
            slope_sign_disagreements=sum(sign(x[KALMAN_FIELDS[0]])!=sign(y[KALMAN_FIELDS[0]]) for x,y in pairs),
            mean_abs_delta={k:sum(abs(x[k]-y[k]) for x,y in pairs)/len(pairs) for k in KALMAN_FIELDS},
            max_abs_delta={k:max(abs(x[k]-y[k]) for x,y in pairs) for k in KALMAN_FIELDS}))
    return dict(status="DESCRIPTIVE_ONLY",window_cap=60,
                snapshots=snapshots,comparisons=comparisons,
                note="Fixed local-level Q=1/R=4; prior completed bars only. No learned covariance, trading gate or parameter selection.")

def path_summary(trace, v):
    """Reconcile filled and empty baskets; retain observed execution identity."""
    # Deferred to avoid regime_features -> warmup_sensitivity import cycle.
    from basket_attribution import check_basket
    rows = [check_basket(b) for b in trace]
    if len(rows) != v["placements"] or sum(len(b["legs"]) for b in rows) != v["fills"]:
        raise ValueError("trace accounting HOLD")
    totals = {k:sum(b[k] for b in rows) for k in ("gross_mid","spread","slippage","fee","pnl")}
    if not math.isclose(totals["pnl"],v["net_pnl"],abs_tol=1e-8):
        raise ValueError("trace net HOLD")
    if not math.isclose(totals["gross_mid"]-totals["spread"]-totals["slippage"]-totals["fee"],
                        totals["pnl"],abs_tol=1e-8):
        raise ValueError("trace components HOLD")
    paths = [dict(start=b["start"],end=b["end"],reason=b["reason"],
                  fills=[(x["side"],x["fill_ts"]) for x in b["legs"]],
                  gross_mid=b["gross_mid"],spread=b["spread"],pnl=b["pnl"]) for b in rows]
    return dict(**totals,baskets=paths)

def cost_path_pair(low, high, low_profile, high_profile):
    """Reprice low path at high costs without changing its observed fills/exits."""
    lo,hi = low["path"],high["path"]
    fee_delta,slip_delta = (b-a for a,b in zip(low_profile,high_profile))
    if fee_delta<0 or slip_delta<0:
        raise ValueError("unordered cost profiles")
    # Config units are fixed at 1 in this experiment.
    fixed_delta = -2*(fee_delta+slip_delta)*low["fills"]
    fixed_high = lo["pnl"]+fixed_delta
    residual = hi["pnl"]-fixed_high
    key=lambda b:(b["start"],b["end"],b["reason"],b["fills"])
    same_path = [key(b) for b in lo["baskets"]]==[key(b) for b in hi["baskets"]]
    if same_path and not math.isclose(residual,0.,abs_tol=1e-8):
        raise ValueError("identical path repricing mismatch HOLD")
    if not math.isclose(fixed_delta+residual,high["pnl"]-low["pnl"],abs_tol=1e-8):
        raise ValueError("cost decomposition HOLD")
    return dict(length=low["length"],rule=low["rule"],low_pnl=lo["pnl"],high_pnl=hi["pnl"],
                low_fills=low["fills"],high_fills=high["fills"],fixed_path_high_pnl=fixed_high,
                direct_cost_delta=fixed_delta,path_residual=residual,same_path=same_path,
                gross_mid_delta=hi["gross_mid"]-lo["gross_mid"],
                spread_delta=hi["spread"]-lo["spread"],
                fee_delta=hi["fee"]-lo["fee"],slippage_delta=hi["slippage"]-lo["slippage"],
                status="NO_FILL_BOTH" if not low["fills"] and not high["fills"] else "OBSERVED_PATH_DIAGNOSTIC")

def evaluate(parts, hour, latency_stress=False, latency_rules=LATENCY_RULES):
    if len(set(latency_rules)) != len(latency_rules) or not set(latency_rules) <= set(RULES):
        raise ValueError("unknown or duplicate latency rule")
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
    snapshots, scenarios, latency_rows = {}, [], []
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
                trace=[]
                v=simulate(scored,cfg,step_at=step_at,trace=trace.append)
                if v["ticks"]!=len(scored) or v["fills"]!=sum(b["fills"] for b in v["baskets"]):
                    raise ValueError("score accounting HOLD")
                if any(b["start"]<start or b["end"]>=start+3600 for b in v["baskets"]):
                    raise ValueError("warmup trading leakage")
                scenarios.append(dict(length=length,rule=rule,fee=fee,slip=slip,pnl=v["net_pnl"],
                    fills=v["fills"],placements=v["placements"],path=path_summary(trace,v),status="TRADED" if v["fills"] else "NO_FILL" if v["placements"] else "NO_PLACEMENT"))
                if latency_stress and length==120 and rule in latency_rules:
                    reference = path_summary(trace,v)
                    for delay in EXIT_LATENCIES_MS:
                        delayed_trace=[]
                        delayed=simulate(scored,cfg,step_at=step_at,trace=delayed_trace.append,
                                         exit_latency_ms=delay)
                        summary=path_summary(delayed_trace,delayed)
                        if delay==0 and (delayed!=v or summary!=reference):
                            raise ValueError("zero latency parity HOLD")
                        requests=delayed.get("exit_requests",[])
                        completed=[x for x in requests if not x["censored"]]
                        if any(x["exit_ts"]-x["intent_ts"]+1e-9<delay/1000 for x in completed):
                            raise ValueError("early delayed exit HOLD")
                        identity=lambda p:[(b["start"],b["end"],b["reason"],b["fills"]) for b in p["baskets"]]
                        censored=delayed.get("latency_censored",0)
                        latency_rows.append(dict(rule=rule,fee=fee,slip=slip,delay_ms=delay,
                            pnl=delayed["net_pnl"],delta_pnl=delayed["net_pnl"]-v["net_pnl"],
                            fills=delayed["fills"],placements=delayed["placements"],
                            mdd=delayed["max_drawdown"],same_path=identity(summary)==identity(reference),
                            exit_requests=requests,censored=censored,
                            status="HOLD_CENSORED" if censored else "TRADED" if delayed["fills"] else "NO_FILL",
                            path=summary))
    if len(COST_PROFILES)!=2:
        raise ValueError("paired cost profiles required")
    indexed={(s["length"],s["rule"],s["fee"],s["slip"]):s for s in scenarios}
    if len(indexed)!=len(scenarios):
        raise ValueError("duplicate scenario HOLD")
    cost_paths=[cost_path_pair(indexed[(n,r,*COST_PROFILES[0])],
                              indexed[(n,r,*COST_PROFILES[1])],*COST_PROFILES)
                for n in LENGTHS for r in RULES]
    comparisons=[]
    for a,b in ((34,60),(34,120),(60,120)):
        pairs=list(zip(snapshots[a],snapshots[b]))
        comparisons.append(dict(a=a,b=b,minutes=len(pairs),
            mean_abs_delta={k:sum(abs(x["features"][k]-y["features"][k]) for x,y in pairs)/len(pairs) for k in FEATURES},
            gate_disagreements={r:sum(x["gates"][r]!=y["gates"][r] for x,y in pairs) for r in RULES}))
    return dict(scored_ticks=len(scored),scored_minutes=len(first),snapshots=snapshots,comparisons=comparisons,scenarios=scenarios,cost_paths=cost_paths,exit_latency=latency_rows,
                kalman_warmup=kalman_warmup_comparison(history,target,start),
                latency_note="Exit-only stress, immediate entry and cancellation assumed; terminal marks are not executable delayed exits. No parameter selection.",
                cost_path_note="Fixed low execution path repricing is arithmetic, not an executable counterfactual; residual includes changed fill/exit/placement path. Unit size fixed at one.")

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

def archive(training,bundle,latency_rules=LATENCY_RULES):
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
        out.append(dict(symbol=b["symbol"],hour_utc=b["hour_utc"],result=evaluate(parts,b["hour_utc"],latency_stress=True,latency_rules=latency_rules)))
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
        for row in result["rows"]:
            print("KALMAN_WARMUP "+json.dumps(dict(symbol=row["symbol"],hour_utc=row["hour_utc"],comparisons=row["result"]["kalman_warmup"]["comparisons"]),allow_nan=False))
            print("COST_PATH "+json.dumps(dict(symbol=row["symbol"],hour_utc=row["hour_utc"],pairs=row["result"]["cost_paths"]),allow_nan=False))
            print("EXIT_LATENCY "+json.dumps(dict(symbol=row["symbol"],hour_utc=row["hour_utc"],
                  rows=[{k:v for k,v in x.items() if k not in ("path","exit_requests")}
                        for x in row["result"]["exit_latency"]]),allow_nan=False))
    else:
        print("SYNTHETIC_SENSITIVITY "+json.dumps({k:v["comparisons"] for k,v in result["cases"].items()}))
