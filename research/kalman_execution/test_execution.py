import unittest
import numpy as np
import pandas as pd
from execution_batch import leg,legs_for,outcome,fixed_intents,signal_mask
from pilot import features,COLS

class ExecutionContracts(unittest.TestCase):
    def setUp(self):
        self.path=np.array([
          [[100,108,96,102],[102,104,100,103],[103,105,100,104],[104,105,102,103]],
          [[100,102,99,101],[90,94,88,92],[92,95,90,94],[94,96,92,95]],
          [[100,105,91,100],[100,101,99,100],[100,101,99,100],[100,101,99,100]],
        ],float)
        self.vol=np.full(3,.02)
    def test_daily_ambiguity_and_gap(self):
        lo,dl,rl,amb=leg(self.path,self.vol,4,1,"open","fixed_stop_first")
        hi,dh,rh,b=leg(self.path,self.vol,4,1,"open","fixed_target_first")
        np.testing.assert_allclose(lo[:2],[-.03,-.10])
        np.testing.assert_allclose(hi[:2],[.06,-.10])
        self.assertTrue(amb[0]);self.assertFalse(amb[1]);self.assertEqual(dl[1],1)
        self.assertTrue((hi>=lo-1e-12).all())
    def test_close_entry_excludes_prior_intraday(self):
        a,d,r,b=leg(self.path,self.vol,4,1,"close","fixed_stop_first")
        self.assertEqual(r[2],0);self.assertAlmostEqual(a[2],0.)
    def test_staggered_entries(self):
        a=legs_for(self.path,self.vol,4,"two_open_tranches","time")
        self.assertEqual(len(a),2);self.assertEqual(a[0][0],.5)
        np.testing.assert_allclose(a[1][1],self.path[:,-1,3]/self.path[:,1,0]-1)
    def test_capacity_and_fee_monotonic(self):
        legs=legs_for(self.path,self.vol,4,"next_open","time")
        adv=np.array([1e5,1e7,2e7])
        a=outcome(legs,adv,self.vol,5000,20)
        b=outcome(legs,adv,self.vol,5000,80)
        self.assertAlmostEqual(a[3][0],.2)
        self.assertTrue((a[0]>=b[0]).all())
        np.testing.assert_allclose(a[0],a[1]-a[2])
    def test_intent_spacing(self):
        mask=np.ones(12,bool);eligible=np.ones(12,bool);eligible[-4:]=False
        np.testing.assert_array_equal(fixed_intents(mask,eligible,4),[0,5])
    def test_signal_label_independence(self):
        dates=pd.bdate_range("2015-01-01",periods=1300)
        rng=np.random.default_rng(123)
        c=pd.Series(100*np.exp(np.cumsum(rng.normal(0,.01,len(dates)))),index=dates)
        b=pd.DataFrame({"adj_close":c,"adj_open":c*.999},index=dates)
        f=features(b,b,b,4);g=f.copy();g.loc[g.index>="2019-01-01",["gross","net"]]=np.nan
        for m in ["trend","momentum","mean_reversion","kalman","benchmark"]:
            pd.testing.assert_series_equal(signal_mask(f,m),signal_mask(g,m))
if __name__=="__main__":unittest.main()
