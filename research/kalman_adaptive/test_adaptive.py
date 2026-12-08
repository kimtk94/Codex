import unittest
import numpy as np
import pandas as pd
from states import kalman,fit_hmm,filter_hmm
from distribution import quantiles,distribution_stats,Q,control_bank,control,anchor_dates,DRAWS
from cross_batch import lagged_rank
class Contracts(unittest.TestCase):
    def test_kalman_prefix(self):
        r=np.random.default_rng(9);s=pd.Series(100*np.exp(np.cumsum(r.normal(0,.02,500))))
        a=kalman(s);t=s.copy();t.iloc[350:]*=3
        pd.testing.assert_frame_equal(a.iloc[:350],kalman(t).iloc[:350])
        self.assertTrue(np.isfinite(a.iloc[1:]).all().all())
    def test_hmm_causal_filter(self):
        rng=np.random.default_rng(5)
        x=np.r_[rng.normal([0,-2],[.2,.1],size=(300,2)),rng.normal([0,2],[1,.2],size=(300,2))]
        p=fit_hmm(x[:500])
        a=filter_hmm(x,p)
        np.testing.assert_allclose(a[:550],filter_hmm(x[:550],p))
        self.assertTrue(((a>=0)&(a<=1)).all())
        self.assertGreater(a[-80:].mean(),a[:200].mean())
    def test_distribution_quantile_order(self):
        y=np.arange(100.)/100
        p,q=quantiles(y,np.full(100,.4),np.array([.1,.2]))
        self.assertTrue((np.diff(q,axis=1)>=0).all())
        a=pd.DataFrame({"actual":p})
        for i,v in enumerate(Q):a[f"q{int(v*100):02d}"]=q[:,i]
        rows,z=distribution_stats(a)
        self.assertEqual(len(rows),5)
        self.assertEqual(z["coverage90"],1.)
        self.assertLess(z["width50"],z["width90"])
    def test_matched_control(self):
        dates=pd.bdate_range("2017-01-02",periods=16)
        p=pd.DataFrame({"signal_date":np.repeat(dates,4),"symbol":["A","B","C","D"]*len(dates),
                        "beta_spy":[.02,.01,-.01,-.02]*len(dates)})
        a=anchor_dates(dates,4);bank,n=control_bank(p,a)
        b,_=control_bank(p,a);np.testing.assert_array_equal(bank,b)
        q=p.rename(columns={"beta_spy":"actual"}).assign(forecast=.0)
        q["gross"]=q.actual;q.loc[q.symbol.eq("A"),"forecast"]=.03
        z=control(q,dates,4,20,bank,n)
        self.assertEqual(z["selected"],len(a))
        self.assertEqual(z["draws"],DRAWS)
        self.assertAlmostEqual(z["observed_mean"],.018/3)
        self.assertGreater(z["observed_minus_random_mean"],0)
    def test_unknown_control_rejected(self):
        d=pd.bdate_range("2017-01-02",periods=16)
        p=pd.DataFrame({"signal_date":d,"symbol":"A","beta_spy":np.nan})
        with self.assertRaises(ValueError):control_bank(p,anchor_dates(d,4))
    def test_lagged_rank_no_future_tie_break(self):
        d=pd.period_range("2017-01",periods=36,freq="M")
        tr=pd.DataFrame({"A":np.ones(24),"B":np.ones(24),"C":np.zeros(24)},index=d[:24])
        te=pd.DataFrame({"A":-np.ones(12),"B":np.ones(12)*5,"C":np.zeros(12)},index=d[24:])
        z=lagged_rank(tr,te,"mean",1)
        self.assertEqual(z["future_selected_mean"],-1.)
        with self.assertRaises(AssertionError):lagged_rank(tr,tr,"mean",1)
if __name__=="__main__":unittest.main()
