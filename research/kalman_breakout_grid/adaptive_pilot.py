"""Compare fixed and adaptive grid on archived quotes, no execution API."""
import argparse
import json
import statistics as st
from pathlib import Path
from baseline import Tick, Config, simulate
from replay_archives import validate
from datetime import datetime, timezone

def prior_atr(ticks, lookback=5):
    bars={}
    for t in ticks:
        m=int(t.ts//60)
        mid=(t.bid+t.ask)/2
        if m not in bars:
            bars[m]=[mid,mid,mid]
        else:
            b=bars[m]
            b[0]=max(b[0],mid)
            b[1]=min(b[1],mid)
            b[2]=mid
    result={}
    for m in sorted(bars):
        if not all(k in bars for k in range(m-lookback-1,m)):
            continue
        tr=[max(bars[k][0]-bars[k][1],
                abs(bars[k][0]-bars[k-1][2]),abs(bars[k][1]-bars[k-1][2]))
            for k in range(m-lookback,m)]
        result[m]=st.mean(tr)
    return result

COST_PROFILES = ((.25, .1), (.5, .25))

def scenarios(ticks, crossed=False):
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    if len({int(t.ts//60) for t in norm})<55:
        raise ValueError("hour coverage HOLD")
    atr=prior_atr(norm)
    # Identical starting opportunity for all models; warmup is not a loss.
    spreads=[t.ask-t.bid for t in norm]
    if not atr:
        raise ValueError("ATR warmup HOLD")
    rows=[]
    pairs = [(p, q) for p in COST_PROFILES for q in COST_PROFILES
             if (p != q) == crossed]
    for (fee, slip), (design_fee, design_slip) in pairs:
        cfg=Config(2.,11,1,fee,slip,10.,10.,300.,120.,.25,11,120000.)
        models = ("atr_cost_floor",) if crossed else ("fixed_2bp","atr_1x","atr_cost_floor")
        for model in models:
            def step_at(t):
                a=atr.get(int(t.ts//60))
                if a is None:
                    return None
                if model=="fixed_2bp":
                    return cfg.step
                if model=="atr_1x":
                    return max(.25,a)
                # Current observed spread; pending grid stays frozen until reset.
                return max(.25,a,4*(t.ask-t.bid),4*2*(design_fee+design_slip))
            r=simulate(norm,cfg,step_at=step_at)
            if r["placements"] != len(r["baskets"])+r["empty_closes"]:
                raise ValueError("placement accounting HOLD")
            if r["fills"] != sum(b["fills"] for b in r["baskets"]):
                raise ValueError("fill accounting HOLD")
            rows.append(dict(model=model,fee=fee,slip=slip,
                             design_fee=design_fee,design_slip=design_slip,pnl=r["net_pnl"],
                             fills=r["fills"],baskets=len(r["baskets"]),
                             skipped_ticks=r["skipped_ticks"],mdd=r["max_drawdown"],
                             placements=r["placements"],empty_closes=r["empty_closes"],
                             evaluated_ticks=r["ticks"],
                             warmup_skips=r["warmup_skips"],spread_skips=r["spread_skips"],
                             median_step=st.median(r["placed_steps"]) if r["placed_steps"] else None,
                             mean_pnl_per_fill=r["net_pnl"]/r["fills"] if r["fills"] else None,
                             trade_status="TRADED" if r["fills"] else "NO_FILL" if r["placements"] else "NO_PLACEMENT",
                             median_spread=st.median(spreads)))
    return rows

def factorial_rows(diagonal, crossed):
    """Keep the legacy comparison separate; label design and execution costs."""
    out=[]
    for s in [*diagonal, *crossed]:
        if s["model"] != "atr_cost_floor":
            continue
        design=(s["design_fee"],s["design_slip"])
        execution=(s["fee"],s["slip"])
        if design not in COST_PROFILES or execution not in COST_PROFILES:
            raise ValueError("unknown cost profile")
        label="low" if design == COST_PROFILES[0] else "high"
        out.append(dict(s,model="atr_cost_floor_design_"+label))
    keys={(s["design_fee"],s["design_slip"],s["fee"],s["slip"]) for s in out}
    expected={(*p,*q) for p in COST_PROFILES for q in COST_PROFILES}
    if len(out)!=4 or keys!=expected:
        raise ValueError("incomplete or duplicate factorial cells")
    return out

def aggregate(rows):
    groups={}
    for row in rows:
        if row["status"]!="EXPLORATORY_ONLY":
            continue
        for s in row["scenarios"]:
            groups.setdefault((row["symbol"],s["model"],s["fee"],s["slip"]),[]).append(s)
    out=[]
    for key,items in sorted(groups.items()):
        pnl=sum(x["pnl"] for x in items)
        fills=sum(x["fills"] for x in items)
        out.append(dict(symbol=key[0],model=key[1],fee=key[2],slip=key[3],
                        hours=len(items),traded_hours=sum(x["fills"]>0 for x in items),
                        positive_hours=sum(x["pnl"]>0 for x in items),
                        sum_independent_hour_pnl=pnl,fills=fills,
                        mean_pnl_per_fill=pnl/fills if fills else None,
                        placements=sum(x["placements"] for x in items),
                        empty_closes=sum(x["empty_closes"] for x in items),
                        no_placement_hours=sum(x["placements"]==0 for x in items),
                        placed_no_fill_hours=sum(x["placements"]>0 and x["fills"]==0 for x in items),
                        filled_baskets=sum(x["baskets"] for x in items),
                        basket_fill_fraction=(
                            sum(x["baskets"] for x in items)/sum(x["placements"] for x in items)
                            if sum(x["placements"] for x in items) else None),
                        spread_skips=sum(x["spread_skips"] for x in items),
                        warmup_skips=sum(x["warmup_skips"] for x in items),
                        evaluated_ticks=sum(x["evaluated_ticks"] for x in items),
                        trade_status=("TRADED" if fills else
                                      "NO_FILL" if any(x["placements"] for x in items)
                                      else "NO_PLACEMENT")))
    return out

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("crypto",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    results=[]
    factorial=[]
    # Frozen matched-hour samples; crypto has only one shared hour.
    fx_hours=("2024-01-15T15","2024-06-12T01","2024-06-12T10",
              "2024-06-12T15","2024-10-18T01","2024-10-18T10")
    samples=[(s,h) for s in ("XAUUSD","EURUSD","USDJPY") for h in fx_hours]
    samples += [(s,"2024-06-12T15") for s in ("BTCUSD","ETHUSD")]
    for symbol,hour in samples:
        root=a.crypto if symbol in ("BTCUSD","ETHUSD") else a.root
        files=[f for f in root.rglob(hour+".csv") if f.parent.name==symbol]
        try:
            if len(files)!=1:
                raise ValueError("missing or duplicate quote file")
            ticks=validate(files[0],symbol)
            base_rows=scenarios(ticks)
            cross_rows=factorial_rows(base_rows,scenarios(ticks,crossed=True))
            row=dict(symbol=symbol,hour=hour,ticks=len(ticks),status="EXPLORATORY_ONLY",
                     scenarios=base_rows)
            factorial.append(dict(row,scenarios=cross_rows))
        except (ValueError,KeyError,OSError) as exc:
            row=dict(symbol=symbol,hour=hour,status="HOLD",error=str(exc))
            factorial.append(dict(row))
        results.append(row)
        print("ADAPTIVE_RESULT "+json.dumps(row,allow_nan=False),flush=True)
    summary=aggregate(results)
    for row in summary:
        print("ADAPTIVE_AGG "+json.dumps(row,allow_nan=False),flush=True)
    factor_summary=aggregate(factorial)
    for row in factor_summary:
        print("COST_FACTORIAL_AGG "+json.dumps(row,allow_nan=False),flush=True)
    a.out.write_text(json.dumps({"rows":results,"aggregate":summary,
        "cost_factorial":{"status":"EXPLORATORY_ONLY",
            "design_profiles":[{"fee":p[0],"slip":p[1]} for p in COST_PROFILES],
            "execution_profiles":[{"fee":p[0],"slip":p[1]} for p in COST_PROFILES],
            "note":"Fixed design rule, not fixed realized fills: execution costs may change exits and re-entry.",
            "rows":factorial,"aggregate":factor_summary}},indent=2,allow_nan=False)+"\n")
    if any(r["status"]=="HOLD" for r in results):
        raise SystemExit("incomplete five-symbol comparison")

if __name__=="__main__":
    main()
