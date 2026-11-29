"""Compare fixed and adaptive grid on archived quotes, no execution API."""
import argparse
import json
import statistics as st
from pathlib import Path
from baseline import Tick, Config, simulate
from replay_archives import validate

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

def scenarios(ticks):
    base=(ticks[0].bid+ticks[0].ask)/2
    norm=[Tick(t.ts,t.bid/base*10000,t.ask/base*10000) for t in ticks]
    if len({int(t.ts//60) for t in norm})<55:
        raise ValueError("hour coverage HOLD")
    atr=prior_atr(norm)
    if not atr:
        raise ValueError("ATR warmup HOLD")
    rows=[]
    for fee,slip in ((.25,.1),(.5,.25)):
        cfg=Config(2.,11,1,fee,slip,10.,10.,300.,120.,.25,11,120000.)
        for model in ("fixed_2bp","atr_1x","atr_cost_floor"):
            def step_at(t):
                a=atr.get(int(t.ts//60))
                if a is None:
                    return None
                if model=="fixed_2bp":
                    return cfg.step
                if model=="atr_1x":
                    return max(.25,a)
                # Current observed spread; pending grid stays frozen until reset.
                return max(.25,a,4*(t.ask-t.bid),4*2*(fee+slip))
            r=simulate(norm,cfg,step_at=step_at)
            rows.append(dict(model=model,fee=fee,slip=slip,pnl=r["net_pnl"],
                             fills=r["fills"],baskets=len(r["baskets"]),
                             skipped_ticks=r["skipped_ticks"],mdd=r["max_drawdown"]))
    return rows

def main():
    p=argparse.ArgumentParser()
    p.add_argument("root",type=Path)
    p.add_argument("crypto",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    results=[]
    # Exactly the shared downloaded hour across all five symbols.
    hour="2024-06-12T15"
    for symbol in ("XAUUSD","EURUSD","USDJPY","BTCUSD","ETHUSD"):
        root=a.crypto if symbol in ("BTCUSD","ETHUSD") else a.root
        files=[f for f in root.rglob(hour+".csv") if f.parent.name==symbol]
        try:
            if len(files)!=1:
                raise ValueError("missing or duplicate quote file")
            ticks=validate(files[0],symbol)
            row=dict(symbol=symbol,hour=hour,ticks=len(ticks),status="EXPLORATORY_ONLY",
                     scenarios=scenarios(ticks))
        except (ValueError,KeyError,OSError) as exc:
            row=dict(symbol=symbol,hour=hour,status="HOLD",error=str(exc))
        results.append(row)
        print("ADAPTIVE_RESULT "+json.dumps(row,allow_nan=False),flush=True)
    a.out.write_text(json.dumps(results,indent=2,allow_nan=False)+"\n")
    if any(r["status"]=="HOLD" for r in results):
        raise SystemExit("incomplete five-symbol comparison")

if __name__=="__main__":
    main()
