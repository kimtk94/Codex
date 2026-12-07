import unittest
import numpy as np
import pandas as pd
from strategy_batch import panel, split, diag, select_nonoverlap, ALL_COLS, SYMBOLS
from multiplicity import joint

class Contracts(unittest.TestCase):
    def test_panel_future_mutation_invariance(self):
        dates=pd.bdate_range("2014-01-01",periods=550)
        symbols=set(SYMBOLS)|{"SMH","^VIX","HYG","LQD","TLT","GLD"}
        rng=np.random.default_rng(2026)
        b={}
        for s in sorted(symbols):
            c=pd.Series(100*np.exp(np.cumsum(rng.normal(0,.01,len(dates)))),index=dates)
            b[s]=pd.DataFrame({"adj_close":c,"adj_open":c*.998})
        a=panel(b,4)
        changed={s:x.copy() for s,x in b.items()}
        for x in changed.values():x.loc[dates[500]:,"adj_close"]*=3
        q=panel(changed,4)
        a=a[a.signal_date<dates[490]].set_index(["signal_date","symbol"]).sort_index()
        q=q[q.signal_date<dates[490]].set_index(["signal_date","symbol"]).sort_index()
        pd.testing.assert_frame_equal(a[ALL_COLS],q[ALL_COLS])
    def test_year_boundaries(self):
        dates=pd.bdate_range("2014-01-01","2018-01-31")
        p=pd.DataFrame({"signal_date":dates,"exit_date":dates+pd.offsets.BDay(4),"target":np.arange(len(dates))%2})
        a,b,c=split(p,2017,3)
        self.assertLess(a.exit_date.max(),b.signal_date.min())
        self.assertLess(b.exit_date.max(),c.signal_date.min())
        self.assertEqual(c.signal_date.min().year,2017)
    def test_reliability_bins(self):
        p=pd.DataFrame({"target":[0,1,0,1],"p":[.1,.8,.3,.6],"prior":[.5]*4,"expected_net20":[.01]*4,"gross":[-.01,.03,-.02,.04]})
        d,b=diag(p)
        self.assertAlmostEqual(d["brier"],(.01+.04+.09+.16)/4)
        self.assertAlmostEqual(d["auc"],1.)
        self.assertEqual(sum(x["n"] for x in b),4)
    def test_nonoverlap(self):
        d=pd.bdate_range("2020-01-01",periods=10)
        p=pd.DataFrame({"symbol":["A"]*10,"signal_date":d,"exit_date":d+pd.offsets.BDay(2),"p":[.7]*10})
        s=select_nonoverlap(p,.6)
        self.assertEqual(len(s),4)
        self.assertTrue((s.signal_date.iloc[1:].to_numpy()>s.exit_date.iloc[:-1].to_numpy()).all())
    def test_joint_multiple_comparisons(self):
        x=np.random.default_rng(8).normal(0,.03,(119,12));x[:,0]+=.03;x[:,1]=0
        a,se,t,p,q,v=joint(x,3,draws=300)
        self.assertFalse(v[1])
        self.assertTrue(np.isnan(q[1]))
        self.assertTrue(np.all(q[v]>=p[v]))
        self.assertTrue(np.all((q[v]>0)&(q[v]<=1)))
        np.testing.assert_allclose(q,joint(x,3,draws=300)[4],equal_nan=True)
if __name__=="__main__":unittest.main()
