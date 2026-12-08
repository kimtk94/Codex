import unittest
import numpy as np
import pandas as pd
from allocation import rebalance,simulate,targets,choose,nested_targets,BASE,POLICIES,START,NEST_START
class Contracts(unittest.TestCase):
    def test_fee_exact_cash_reconciliation(self):
        h=np.array([[60000.,40000.],[0.,0.]])
        cash=np.array([0.,100000.]);w=np.array([[0.,1.],[.4,.4]])
        d,c,f,t=rebalance(h,cash,w,.008)
        np.testing.assert_allclose(d.sum(axis=1)+c+f,100000.)
        np.testing.assert_allclose(f,.008*np.abs(d-h).sum(axis=1))
        self.assertGreater(f[0],f[1])
        self.assertTrue((c>=0).all())
    def test_fee_on_initial_and_switch(self):
        r=np.array([[.1,-.1],[.1,.2]])
        b=np.zeros_like(r);w=np.array([[[1.,0.]],[[0.,1.]]])
        a=simulate(r,b,w,0);z=simulate(r,b,w,80)
        self.assertAlmostEqual(a["nav"][-1,0],BASE*1.1*1.2)
        self.assertLess(z["nav"][-1,0],a["nav"][-1,0])
        self.assertTrue((z["fee"]>0).all())
        self.assertTrue((z["min_cash"]>=0).all())
    def test_static_hold_no_rebalance_after_initial(self):
        r=np.array([[.1,-.1],[.1,.2]])
        b=np.zeros_like(r);w=np.full((2,1,2),.5)
        a=simulate(r,b,w,20,hold=True)
        self.assertEqual(a["fee"][1,0],0.)
        self.assertEqual(a["turnover"][1,0],0.)
    def test_causal_monthly_targets(self):
        rng=np.random.default_rng(9);r=rng.normal(.001,.03,(60,25));b=rng.normal(0,.02,r.shape)
        a=targets(r,b);q=r.copy();q[48:]+=1.
        z=targets(q,b)
        np.testing.assert_array_equal(a[:49-START],z[:49-START])
        self.assertTrue((a>=0).all())
        self.assertTrue(np.all(a.sum(axis=2)<=1+1e-12))
    def test_tie_and_zero_variance(self):
        a=np.tile([.1,.1,0.],(24,1))
        self.assertEqual(choose(a,"mean",1)[0],0)
        with self.assertRaises(ValueError):choose(a,"risk_scaled",1)
    def test_nested_selector_uses_past_and_replays_targets(self):
        d=pd.period_range("2020-01",periods=36,freq="M")
        rng=np.random.default_rng(8);x=rng.normal(0,.02,(36,len(POLICIES)))
        x[:24,0]+=.2;x[24:,1]+=100.
        w=np.zeros((36,len(POLICIES),2));w[:,:,0]=1.;w[:,0]=[0.,1.]
        y,a=nested_targets(w,{"return":x},{"return":np.zeros((36,1))},d)
        self.assertEqual(a[0]["chosen_policy_index"],0)
        self.assertEqual(a[0]["train_last"],"2021-12")
        np.testing.assert_array_equal(y[:,0],w[24:,0])
if __name__=="__main__":unittest.main()
