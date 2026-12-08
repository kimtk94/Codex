import unittest,io,zipfile
import numpy as np
import pandas as pd
from optimizer import capped_proportional,solve,target_grid,simulate,CONFIG,CAP,START
from attribution import regression,tail,risk,parse

class Contracts(unittest.TestCase):
    def test_capped_and_optimized_weights(self):
        rng=np.random.default_rng(2);r=rng.normal(0,.05,(36,20));r[:,0]*=.1
        for method in ("equal","inverse_vol","min_variance","min_cvar"):
            w=solve(r,method)
            self.assertAlmostEqual(w.sum(),1.);self.assertGreaterEqual(w.min(),-1e-8);self.assertLessEqual(w.max(),CAP+1e-8)
        w=capped_proportional(np.r_[1000.,np.ones(19)])
        self.assertAlmostEqual(w[0],CAP)
    def test_cvar_objective(self):
        r=np.random.default_rng(12).normal(.005,.05,(36,20))
        w=solve(r,"min_cvar")
        self.assertGreaterEqual(tail(r@w),tail(r.mean(axis=1))-1e-8)
    def test_targets_no_future(self):
        rng=np.random.default_rng(9);r=rng.normal(.002,.03,(40,25));b=rng.normal(0,.02,r.shape)
        w=target_grid(r,b);x=r.copy();x[38:]+=1
        np.testing.assert_allclose(w[:3],target_grid(x,b)[:3],atol=1e-9)
    def test_guard_after_observed_loss(self):
        r=np.full((3,20),.01);r[0]=-.20;b=np.zeros_like(r)
        w=np.full((3,len(CONFIG),20),.05)
        a,x=simulate(r,b,w,0)
        for j,(_,_,guard) in enumerate(CONFIG):
            self.assertAlmostEqual(x["target_exposure"][0,j],1.)
            self.assertAlmostEqual(x["target_exposure"][1,j],.5 if guard!="none" else 1.)
        self.assertTrue((a["min_cash"]>=0).all())
    def test_factor_regression_recovery(self):
        rng=np.random.default_rng(8);f=pd.DataFrame({"mkt":rng.normal(0,.04,60),"rf":.002})
        y=(.003+1.2*f.mkt+f.rf).to_numpy()[:,None]
        co,res,r2,se=regression(y,f,["mkt"])
        np.testing.assert_allclose(co[:,0],[.003,1.2],atol=1e-12)
        self.assertAlmostEqual(r2[0],1.)
        self.assertLess(se[0],1e-10)
    def test_empirical_es(self):
        x=np.arange(1.,11.)
        self.assertEqual(tail(x,.05),1.)
        self.assertAlmostEqual(tail(x,.15),4/3)
        r=risk(np.array([-.2,.1,.1]),np.zeros(3))
        self.assertAlmostEqual(r["monthly_mdd"],-.2)
    def test_monthly_factor_units(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:z.writestr("factor.csv","heading\n201701, 2.5\n201702, -3.5\n2017,99\n")
        a=parse(b.getvalue(),["mom"])
        np.testing.assert_allclose(a.mom,[.025,-.035])
if __name__=="__main__":unittest.main()
