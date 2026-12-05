"""Causal completed-minute breakout event study; research only."""
import argparse
import bisect
import json
import math
import statistics
from pathlib import Path
from baseline import load_ticks

HORIZONS=(30,60,300)

def causal_features(bars):
    """Completed bars only; exploratory fixed local-level Kalman in bp.
    Prior features use five bars (four close changes); signal-inclusive use six.
    """
    closes=[b[3] for b in bars]
    scale=10000/closes[0]
    changes=[abs(y-x) for x,y in zip(closes,closes[1:])]
    travel=sum(changes)
    tr=[max(b[1]-b[2],abs(b[1]-p[3]),abs(b[2]-p[3]))
        for p,b in zip(bars,bars[1:])]
    x=0.
    p=1.
    previous=x
    for v in closes[1:]:
        previous=x
        p+=1.
        k=p/(p+4.)
        x+=k*((v-closes[0])*scale-x)
        p*=1-k
    return dict(er_5min=abs(closes[-1]-closes[0])/travel if travel else 0.,
                atr_5min_bps=statistics.mean(tr)*scale,
                kalman_slope_bps=x-previous,
                kalman_q=1.,kalman_r=4.)

def study(ticks, max_delay=5, max_gap=10, horizons=HORIZONS):
    if not horizons or any(type(h) is not int or h<=0 for h in horizons) or len(set(horizons))!=len(horizons):
        raise ValueError("invalid horizons")
    ticks=list(ticks)
    if len(ticks)<2:
        raise ValueError("insufficient ticks")
    times=[t.ts for t in ticks]
    if any(not all(map(math.isfinite,(t.ts,t.bid,t.ask))) or not 0<t.bid<=t.ask
           for t in ticks) or any(b<a for a,b in zip(times,times[1:])):
        raise ValueError("invalid quote stream")
    bars={}
    for t in ticks:
        m=int(t.ts//60)
        v=(t.bid+t.ask)/2
        if m not in bars:
            bars[m]=[v,v,v,v,t.ts,t.ts]
        else:
            b=bars[m]
            b[1]=max(b[1],v)
            b[2]=min(b[2],v)
            b[3]=v
            b[5]=t.ts
    events=[]
    rejected_prior_gap=0
    next_allowed=-math.inf
    for m,b in sorted(bars.items()):
        keys=list(range(m-5,m+1))
        if not all(k in bars for k in keys):
            continue
        signal=(m+1)*60
        if signal<next_allowed:
            continue
        # A minute bar must span its boundary neighborhoods.
        if any(bars[k][4]-k*60>max_delay or (k+1)*60-bars[k][5]>max_delay
               for k in keys):
            continue
        left=bisect.bisect_left(times,keys[0]*60)
        right=bisect.bisect_left(times,signal)
        if any(times[k+1]-times[k]>max_gap for k in range(left,right-1)):
            rejected_prior_gap+=1
            continue
        prev=[bars[k] for k in keys[:-1]]
        upper=max(x[1] for x in prev)
        lower=min(x[2] for x in prev)
        side=1 if b[3]>upper else -1 if b[3]<lower else 0
        if not side:
            continue
        # Features frozen at signal; do not use any future quote to choose events.
        boundary=upper if side==1 else lower
        event=dict(signal_utc=signal,side=side,boundary=boundary,signal_mid=b[3],
                   prior_range_bps=(upper-lower)/b[3]*10000,labels={},
                   features=causal_features([bars[k] for k in keys]),
                   prior_features=causal_features(prev))
        events.append(event)
        next_allowed=signal+max(horizons)
        i=bisect.bisect_left(times,signal)
        if i==len(ticks) or times[i]-signal>max_delay:
            event["entry_status"]="HOLD"
            event["entry_hold_reason"]="no_timely_entry_quote"
            continue
        e=ticks[i]
        entry=e.ask if side==1 else e.bid
        event.update(entry_status="OBSERVED",entry_utc=e.ts,entry_price=entry,
                     entry_spread_bps=(e.ask-e.bid)/entry*10000)
        for h in horizons:
            target=e.ts+h
            j=bisect.bisect_left(times,target)
            reason=None
            if j==len(ticks):
                reason="end_of_sample"
            elif times[j]-target>max_delay:
                reason="late_exit_quote"
            elif any(times[k+1]-times[k]>max_gap for k in range(i,j)):
                reason="internal_quote_gap"
            if reason:
                event["labels"][str(h)]=dict(status="HOLD",reason=reason)
                continue
            window=ticks[i:j+1]
            # Liquidation-side quote, before commissions and extra slippage.
            returns=[side*((t.bid if side==1 else t.ask)-entry)/entry*10000 for t in window]
            reverted=any(side*((t.bid+t.ask)/2-boundary)<=0 for t in window)
            event["labels"][str(h)]=dict(status="OBSERVED",quote_return_bps=returns[-1],
                mfe_bps=max(returns),mae_bps=min(returns),reverted=reverted)
    summary={}
    for h in horizons:
        values=[e["labels"].get(str(h),{}) for e in events]
        valid=[x for x in values if x.get("status")=="OBSERVED"]
        summary[str(h)]=dict(observed=len(valid),hold=len(events)-len(valid),
          mean_quote_return_bps=statistics.mean(x["quote_return_bps"] for x in valid) if valid else None,
          revert_rate=sum(x["reverted"] for x in valid)/len(valid) if valid else None)
    return dict(status="PILOT_UNCERTIFIED",events=events,summary=summary,rejected_prior_gap=rejected_prior_gap)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("quotes",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    r=study(load_ticks(a.quotes))
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("EVENT_SUMMARY "+json.dumps(r["summary"],allow_nan=False),flush=True)
