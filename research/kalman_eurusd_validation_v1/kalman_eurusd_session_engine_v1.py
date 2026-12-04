"""Offline synthetic-only integration of frozen EURUSD V1; no provider or broker IO.
Time is seconds relative to 05:00 UTC. Input is an in-memory synthetic fixture.
"""
import bisect, hashlib, json, math, statistics
from pathlib import Path
import kalman_eurusd_sma20_freeze_v1 as frozen
ROOT=Path(__file__).resolve().parent
FREEZE_SHA='33bab72b37c9220522679b8cbf5a0df9912131791d4c6e48280c53e9d8237c63'
DURATION=39600

def verify_pins():
    p=ROOT/'kalman_eurusd_sma20_freeze_v1.json'
    if hashlib.sha256(p.read_bytes()).hexdigest()!=FREEZE_SHA: raise ValueError('freeze digest mismatch')
    manifest=json.loads(p.read_text()); name='kalman_eurusd_sma20_freeze_v1.py'
    if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=manifest['source_pins'][name]: raise ValueError('strategy digest mismatch')
    return manifest

def qc(rows):
    if not rows: raise ValueError('EMPTY')
    prev=None; minutes=set(); maxgap=0.
    for t,b,a in rows:
        if not all(math.isfinite(x) for x in (t,b,a)) or not (0<=t<DURATION and 0<b<=a): raise ValueError('QUOTE_INVALID')
        if prev is not None:
            if t<=prev: raise ValueError('NONINCREASING_TIMESTAMP')
            maxgap=max(maxgap,t-prev)
        else: maxgap=t
        minutes.add(int(t//60));prev=t
    maxgap=max(maxgap,DURATION-prev)
    if maxgap>120: raise ValueError('GAP_GT_120')
    if len(minutes)!=660: raise ValueError('MISSING_MINUTE')
    return {'quotes':len(rows),'minutes':len(minutes),'max_gap_seconds':maxgap,'hours':11}

def replay(rows):
    """Pure mechanics: no file or network data reader. Fail closed at full session level."""
    try: quality=qc(rows)
    except ValueError as e: return {'status':'QC_HOLD','reason':str(e),'metrics':None}
    ts=[r[0] for r in rows]; closes={}
    for t,b,a in rows: closes[int(t//60)]=(b+a)/2
    ledger=[]; trades=[]; censor=[]
    for hour in range(2,11):
        start=hour*3600; stop=start+3600
        first=bisect.bisect_left(ts,start); scale=10000/((rows[first][1]+rows[first][2])/2)
        opp=[]; indexes={}
        for m in range(44):
            t=start+m*60;i=bisect.bisect_left(ts,t)
            if i>=len(ts) or ts[i]>=t+60:
                opp.append({'minute':m,'side':None});censor.append({'hour':hour,'minute':m,'reason':'SIGNAL_MISSING'});continue
            _,b,a=rows[i];s=frozen.signal(closes,hour*60+m,(a-b)*scale)
            opp.append({'minute':m,'side':s['side']});indexes[m]=i
        for record in frozen.schedule(opp):
            m=record['minute'];r={'hour':hour,**record};ledger.append(r)
            if r['state']!='TRADE_ATTEMPT': continue
            i=indexes[m]+1; deadline=start+(m+1)*60
            if i>=len(ts) or ts[i]>=deadline:
                censor.append({'hour':hour,'minute':m,'reason':'ENTRY_MISSING'});continue
            et,b,a=rows[i]; j=bisect.bisect_left(ts,et+900)
            if j>=len(ts) or ts[j]>et+960 or ts[j]>=min(stop,start+(m+17)*60):
                censor.append({'hour':hour,'minute':m,'reason':'EXIT_MISSING'});continue
            xt,eb,ea=rows[j]
            entry=(et,b*scale,a*scale);exit=(xt,eb*scale,ea*scale)
            trades.append({'hour':hour,'minute':m,'side':r['side'],'entry_time':et,'exit_time':xt,'costs':{k:frozen.economics(r['side'],entry,exit,k) for k in frozen.COSTS}})
    assert len(ledger)==396
    for a,b in zip(trades,trades[1:]): assert a['exit_time']<b['entry_time']
    if censor: return {'status':'EXECUTION_HOLD','qc':quality,'decisions':len(ledger),'censors':censor,'ledger':ledger,'metrics':None,'executed_for_diagnostics':len(trades)}
    metrics={}
    for k in frozen.COSTS:
        x=[r['costs'][k]['net'] for r in trades]; gp=sum(v for v in x if v>0);gl=-sum(v for v in x if v<0)
        equity=peak=dd=0.
        for v in x: equity+=v;peak=max(peak,equity);dd=max(dd,peak-equity)
        metrics[k]={'trades':len(x),'net':sum(x),'gross_positive_net_trades':gp,'gross_negative_net_trades':gl,'pf':gp/gl if gl else None,'realized_drawdown_units':dd}
    return {'status':'SYNTHETIC_MECHANICS_PASS','qc':quality,'decisions':len(ledger),'ledger':ledger,'trades':trades,'metrics':metrics}

def fixture(kind='trend'):
    return [(t,1.1+(t*.000002 if kind=='trend' else 0)-.000005,1.1+(t*.000002 if kind=='trend' else 0)+.000005) for t in range(0,DURATION,10)]

if __name__=='__main__':
    import sys
    if sys.argv[1:]!=['--synthetic-only']: raise SystemExit('Only --synthetic-only allowed; no real data ingestion or OOS access')
    verify_pins(); out={k:replay(fixture(k)) for k in ('trend','flat')}
    print(json.dumps({k:{a:v[a] for a in ('status','qc','decisions','metrics')} for k,v in out.items()},indent=2,allow_nan=False))
