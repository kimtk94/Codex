"""Research only. Pure signal and schedule contract; no network, orders or data access.
Run --self-test for synthetic checks; no observed validation/OOS data is read.
"""
import math, statistics, datetime as dt, sys, json, hashlib
from pathlib import Path
H=15; STEP=17; COSTS={'low':(.25,.1),'mid':(.375,.175),'high':(.5,.25)}

def signal(closes, decision_minute, signal_spread):
    # Input: raw midpoint closes; spread: normalized to first midpoint of score hour.
    w=[closes[k] for k in range(decision_minute-60,decision_minute)]
    if any(not math.isfinite(v) or v<=0 for v in w) or not math.isfinite(signal_spread) or signal_spread<0: raise ValueError('invalid data')
    own=(statistics.mean(w[-20:])/w[-1]-1)*10000
    typical=statistics.median(abs(w[i]/w[i-H]-1)*10000 for i in range(H,60))
    threshold=2*(signal_spread+2*sum(COSTS['low']))
    side=(1 if own>0 else -1 if own<0 else 0) if typical>=threshold and abs(own)>=threshold else 0
    return {'own':own,'typical':typical,'threshold':threshold,'side':side}

def schedule(opportunities):
    """Exactly 44 scheduled minute rows (0..43) per full QC hour.
    First eligible decision, then 17 minute cooldown even if entry/exit is censored.
    `side` is computed without future prices. Censoring never alters later decisions.
    """
    if [v['minute'] for v in opportunities]!=list(range(44)): raise ValueError('incomplete minute universe')
    next_minute=0; out=[]
    for v in opportunities:
        m=v['minute']; side=v['side']
        if side not in (-1,0,1,None): raise ValueError('invalid side')
        if m<next_minute: state='COOLDOWN'
        elif side is None: state='SIGNAL_MISSING_HOLD'
        elif not side: state='NO_TRADE'
        else:
            next_minute=m+STEP
            state='TRADE_ATTEMPT'
        out.append({'minute':m,'side':side,'state':state})
    return out

def economics(side,entry,exit,cost):
    if side not in (-1,1): raise ValueError('invalid side')
    if cost not in COSTS: raise ValueError('invalid cost')
    et,b,a=entry; xt,eb,ea=exit
    if not all(math.isfinite(v) for v in (*entry,*exit)) or not (0<b<=a and 0<eb<=ea and 900<=xt-et<=960): raise ValueError('invalid execution')
    fee,slip=COSTS[cost];gross=side*((eb+ea-b-a)/2); spread=(a-b+ea-eb)/2
    return {'gross':gross,'spread':spread,'fee':2*fee,'slippage':2*slip,'net':gross-spread-2*(fee+slip)}

def make_dates():
    # Quote-blind prospective date inventory. No holiday substitutions.
    d=dt.date(2026,12,3); days=[]
    while len(days)<100:
        if d.weekday()<5: days.append(d.isoformat())
        d+=dt.timedelta(days=1)
    return {'validation':days[:20],'oos':days[20:]}

def authorize_date(split,date,symbol,validation_pass=False):
    if symbol!='EURUSD' or split not in ('validation','oos') or date not in make_dates()[split]: raise ValueError('outside frozen scope')
    if split=='oos' and validation_pass is not True: raise ValueError('OOS locked')
    return True

def test():
    import unittest
    class T(unittest.TestCase):
        def test_prefix(self):
            c={i:1+i*.0001 for i in range(120)}; r=signal(c,60,.1);self.assertEqual(r,signal({i:c[i] for i in range(60)},60,.1));self.assertEqual(r['side'],-1)
        def test_flat(self): self.assertEqual(signal({i:1. for i in range(60)},60,0.)['side'],0)
        def test_spread(self): self.assertEqual(signal({i:1+i*.0001 for i in range(60)},60,100.)['side'],0)
        def test_missing(self):
            with self.assertRaises(KeyError): signal({i:1. for i in range(59)},60,0.)
        def test_nonfinite(self):
            with self.assertRaises(ValueError): signal({i:float('nan') for i in range(60)},60,0.)
        def test_chronology(self):
            rows=[{'minute':i,'side':1} for i in range(44)];self.assertEqual([r['minute'] for r in schedule(rows) if r['state']=='TRADE_ATTEMPT'],[0,17,34])
        def test_first_eligible(self):
            rows=[{'minute':i,'side':int(i>=4)} for i in range(44)];self.assertEqual([r['minute'] for r in schedule(rows) if r['state']=='TRADE_ATTEMPT'],[4,21,38])
        def test_censor_invariant(self):
            rows=[{'minute':i,'side':1,'exit_censored':False} for i in range(44)];a=schedule(rows);rows[0]['exit_censored']=True;self.assertEqual(a,schedule(rows))
        def test_missing_minute(self):
            with self.assertRaises(ValueError): schedule([{'minute':0,'side':1}])
        def test_cost_monotonic(self):
            x=[economics(1,(0,9999,10001),(900,10009,10011),k)['net'] for k in COSTS];self.assertTrue(x[0]>x[1]>x[2]);self.assertAlmostEqual(x[0]-x[2],.8)
        def test_bidask(self): self.assertAlmostEqual(economics(-1,(0,9999,10001),(900,9989,9991),'low')['net'],7.3)
        def test_exit_delay(self):
            with self.assertRaises(ValueError): economics(1,(0,1,2),(961,2,3),'low')
        def test_partition(self):
            d=make_dates();self.assertEqual((len(d['validation']),len(d['oos'])),(20,80));self.assertFalse(set(d['validation'])&set(d['oos']));self.assertLess(max(d['validation']),min(d['oos']))
        def test_oos_lock(self):
            with self.assertRaises(ValueError): authorize_date('oos',make_dates()['oos'][0],'EURUSD')
        def test_wrong_split(self):
            with self.assertRaises(ValueError): authorize_date('validation',make_dates()['oos'][0],'EURUSD')
        def test_old_date(self):
            with self.assertRaises(ValueError): authorize_date('validation','2024-07-01','EURUSD')
        def test_symbol(self):
            with self.assertRaises(ValueError): authorize_date('validation',make_dates()['validation'][0],'USDJPY')
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(T));return result.wasSuccessful()
if __name__=='__main__':
    if sys.argv[1:]==['--self-test']: sys.exit(0 if test() else 1)
    raise SystemExit('Research only: use --self-test; no market data reader or broker integration.')
