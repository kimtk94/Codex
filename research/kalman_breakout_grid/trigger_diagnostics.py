"""Read-only placement diagnostics: observed quote touches, not counterfactual fills."""
import argparse
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks
from adaptive_pilot import prior_atr, COST_PROFILES
from regime_features import prior_features
from directional_grid import MODELS, SPACING, direction, archive
from grid_spacing import spacing
from backfill_resume import validate_restore

def observe(ticks, start, end, basket, side):
    """Index boundaries preserve ordering even with duplicate timestamps."""
    if not 0 <= start <= end < len(ticks):
        raise ValueError("trace boundary HOLD")
    p=basket["placement"]
    mid,step=p["mid"],p["step"]
    if step<=0 or side not in (-1,0,1):
        raise ValueError("invalid placement")
    if ticks[start].ts!=basket["start"] or ticks[end].ts!=basket["end"]:
        raise ValueError("trace timestamp HOLD")
    stop=end if basket["reason"]=="timeout" else end+1
    quotes=ticks[start+1:stop]
    up,down=mid+step,mid-step
    first_up=next((t.ts-basket["start"] for t in quotes if t.ask>=up),None)
    first_down=next((t.ts-basket["start"] for t in quotes if t.bid<=down),None)
    allowed=(side in (0,1) and first_up is not None) or (side in (0,-1) and first_down is not None)
    opposite=(side==1 and first_down is not None) or (side==-1 and first_up is not None)
    if bool(basket["legs"])!=allowed:
        raise ValueError("first-level touch/fill mismatch HOLD")
    censored=basket["reason"]=="end_of_sample"
    if allowed:
        status="FILLED"
    elif censored:
        status="CENSORED_NO_FILL"
    elif opposite:
        status="OPPOSITE_TOUCH_ONLY"
    else:
        status="NEITHER_TOUCH"
    max_ask=max((t.ask for t in quotes),default=None)
    min_bid=min((t.bid for t in quotes),default=None)
    return dict(status=status,side=side,reason=basket["reason"],start=basket["start"],
        end=basket["end"],step=step,spread=p["spread"],observations=len(quotes),
        up_touch_seconds=first_up,down_touch_seconds=first_down,
        up_remaining_steps=max(0.,up-max_ask)/step if max_ask is not None else None,
        down_remaining_steps=max(0.,min_bid-down)/step if min_bid is not None else None,
        fills=len(basket["legs"]),pnl=basket["pnl"])

def evaluate(ticks):
    ticks=list(ticks)
    if not ticks or len({int(t.ts//60) for t in ticks})<55:
        raise ValueError("coverage HOLD")
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    feats,atr=prior_features(norm),prior_atr(norm)
    eligible=set(feats)&set(atr)
    if not eligible:
        raise ValueError("warmup HOLD")
    rows=[]
    for fee,slip in COST_PROFILES:
        for space in SPACING:
            for model in MODELS:
                cfg=Config(2.,11,1.,fee,slip,10.,10.,300.,120.,.25,11,120000.)
                i=-1
                placed=None
                details=[]
                def stream():
                    nonlocal i
                    for i,t in enumerate(norm):
                        yield t
                def step_at(t):
                    nonlocal placed
                    m=int(t.ts//60)
                    if m not in eligible or (model=="regime_both" and direction(model,feats[m])==0):
                        return None
                    placed=i
                    return spacing(space,atr[m],t.ask-t.bid)
                def side_at(t):
                    return direction(model,feats.get(int(t.ts//60)))
                directional=model in ("kalman_sign","kalman_regime")
                def trace(b):
                    side=side_at(norm[placed]) if directional else 0
                    details.append(observe(norm,placed,i,b,side))
                v=simulate(stream(),cfg,step_at=step_at,trace=trace,direction_at=side_at if directional else None)
                if len(details)!=v["placements"] or sum(d["fills"] for d in details)!=v["fills"] or not math.isclose(sum(d["pnl"] for d in details),v["net_pnl"],abs_tol=1e-8):
                    raise ValueError("trace reconciliation HOLD")
                rows.append(dict(model=model,spacing=space,fee=fee,slip=slip,
                    placements=v["placements"],fills=v["fills"],pnl=v["net_pnl"],details=details))
    return rows

def summarize(rows):
    groups=defaultdict(list)
    for r in rows:
        groups[(r["symbol"],r["model"],r["spacing"],r["fee"],r["slip"])].append(r)
    out=[]
    for (symbol,model,space,fee,slip),g in sorted(groups.items()):
        d=[x for r in g for x in r["details"]]
        counts=Counter(x["status"] for x in d)
        misses=[x for x in d if x["status"]=="NEITHER_TOUCH"]
        remaining=[min(v) for x in misses if (v:=[x[k] for k in ("up_remaining_steps","down_remaining_steps") if x[k] is not None])]
        out.append(dict(symbol=symbol,model=model,spacing=space,fee=fee,slip=slip,
            hours=len(g),no_placement_hours=sum(not r["placements"] for r in g),
            placements=len(d),filled=counts["FILLED"],opposite_only=counts["OPPOSITE_TOUCH_ONLY"],
            neither=counts["NEITHER_TOUCH"],censored=counts["CENSORED_NO_FILL"],
            median_nearest_remaining_steps=statistics.median(remaining) if remaining else None))
    return out

def run(root, reference):
    root=Path(root)
    coverage=validate_restore(root)
    ref=json.loads(Path(reference).read_text())
    if coverage!={"reusable_uncertified":13,"prior_hold":7,"pending":340}:
        raise ValueError("frozen coverage HOLD")
    # The archived directional replay is the independently produced comparator.
    baseline=archive(root)
    if baseline["summary"]!=ref["cumulative"]:
        raise ValueError("reference replay HOLD")
    rows=[]
    for h in baseline["rows"]:
        s,t=h["symbol"],h["hour_utc"]
        path=root/"train"/s/t/(t+".csv")
        vals=evaluate(load_ticks(path))
        for v,b in zip(vals,h["scenarios"],strict=True):
            if any(v[k]!=b[k] for k in ("model","spacing","fee","slip","placements","fills","pnl")):
                raise ValueError("scenario mismatch HOLD")
            rows.append(dict(v,symbol=s,hour_utc=t))
    if len(rows)!=208:
        raise ValueError("scenario coverage HOLD")
    return dict(status="EXPLORATORY_ONLY",coverage=coverage,rows=rows,summary=summarize(rows),
        note="Observed first-level quote touches only; opposite touch does not imply profitable counterfactual execution. Timeout quote excluded, end-of-sample no-fill censored. Independent training hours; no tuning.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root")
    p.add_argument("reference")
    p.add_argument("out",type=Path)
    a=p.parse_args()
    v=run(a.root,a.reference)
    a.out.write_text(json.dumps(v,indent=2,allow_nan=False)+"\n")
    print("TRIGGER_DIAGNOSTICS "+json.dumps(v["summary"],allow_nan=False))
