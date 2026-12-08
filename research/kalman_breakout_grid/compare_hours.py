"""Matched-hour cross-asset pilot; normalized price and explicit cost scenarios."""
import argparse
import json
import statistics as st
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks

def evaluate(path, symbol):
    ticks=list(load_ticks(path))
    if len(ticks)<2:
        raise ValueError("insufficient quotes")
    mid=lambda t:(t.bid+t.ask)/2
    base=mid(ticks[0])
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    gaps=[b.ts-a.ts for a,b in zip(ticks,ticks[1:])]
    spreads=[t.ask-t.bid for t in norm]
    minutes={}
    for t in norm:
        minutes[int(t.ts//60)]=mid(t)
    closes=list(minutes.values())
    travel=sum(abs(b-a) for a,b in zip(closes,closes[1:]))
    er=abs(closes[-1]-closes[0])/travel if travel else 0.
    # Completeness checks for an hourly pilot, not exchange certification.
    coverage=len(minutes)
    if coverage<55 or max(gaps)>120:
        raise ValueError(f"coverage HOLD: minutes={coverage}, max_gap={max(gaps)}")
    scenarios=[]
    for step in (1.,2.,4.):
        for fee,slip in ((.25,.1),(.5,.25)):
            # One normalized unit represents initial quote notional $10,000.
            # Synthetic capital is unlevered maximum simultaneous notional.
            cfg=Config(step,11,1,fee,slip,10.,10.,300.,120.,.25,11,120000.)
            r=simulate(norm,cfg)
            scenarios.append(dict(step_bps=step,fee_bps_side=fee,
                slippage_bps_side=slip,fills=r["fills"],
                baskets=len(r["baskets"]),net_pnl=r["net_pnl"],
                max_drawdown=r["max_drawdown"],
                skipped_ticks=r["skipped_ticks"],
                stop_baskets=sum(b["reason"]=="stop" for b in r["baskets"]),
                take_baskets=sum(b["reason"]=="take" for b in r["baskets"])))
    return dict(symbol=symbol,source_file=path.name,first_utc=ticks[0].ts,
                ticks=len(ticks),minutes=coverage,max_gap_seconds=max(gaps),
                spread_median_bps=st.median(spreads),
                spread_p95_bps=sorted(spreads)[int(.95*(len(spreads)-1))],
                range_bps=max(map(mid,norm))-min(map(mid,norm)),
                efficiency_ratio_1min=er,scenarios=scenarios,
                status="PILOT_UNCERTIFIED")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("symbol")
    p.add_argument("directory",type=Path)
    a=p.parse_args()
    rows=[]
    files=sorted(a.directory.glob("*.csv"))
    if not files:
        raise ValueError("no quotes")
    for f in files:
        try:
            row=evaluate(f,a.symbol)
        except ValueError as e:
            row=dict(symbol=a.symbol,source_file=f.name,status="HOLD",error=str(e))
        rows.append(row)
        print("PILOT_RESULT "+json.dumps(row,allow_nan=False),flush=True)
    (a.directory/"comparison.json").write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    if any(r["status"]=="HOLD" for r in rows):
        raise SystemExit("coverage HOLD; no complete comparison")

if __name__=="__main__":
    main()
