import unittest
import numpy as np
from portfolio_batch import simulate, candidate_alloc, project_simplex, METHODS, BASE_CASH
from stress import indices

class Contracts(unittest.TestCase):
    def fixture(self,h=1):
        o=np.array([[100.,100.],[100.,100.],[120.,90.],[120.,90.],[120.,90.]])
        c=np.array([[100.,100.],[110.,90.],[120.,90.],[120.,90.],[120.,90.]])
        cand=np.zeros((5,2),bool);cand[0,0]=True
        w=np.ones((5,len(METHODS),2));order=np.tile(np.array([0,1]),(5,1))
        bench={"SPY":(o[:,0],c[:,0]),"QQQ":(o[:,1],c[:,1])}
        return o,c,cand,w,order,h,bench
    def test_next_open_roundtrip_fees(self):
        eq,ret,exp,matched,turnover,fills,cash,gross,observed=simulate(*self.fixture(),policies=[("equal",3,20)])
        stake=BASE_CASH/3
        expected=BASE_CASH-stake*1.001+stake*1.10*.999
        self.assertAlmostEqual(eq[0,0],BASE_CASH,places=8)
        self.assertAlmostEqual(eq[-1,0],expected,places=8)
        self.assertEqual(fills[0],1)
        self.assertEqual(observed[0],1)
        self.assertGreaterEqual(cash[0],-1e-7)
        self.assertAlmostEqual(exp[1,0],stake/(BASE_CASH-stake*.001))
    def test_exit_cash_not_available_until_close(self):
        o,c,cand,w,order,h,bench=self.fixture(2)
        cand[1,1]=True
        eq,ret,exp,matched,turnover,fills,cash,gross,observed=simulate(o,c,cand,w,order,h,bench,policies=[("equal",1,20)])
        self.assertEqual(fills[0],1)
        self.assertEqual(observed[0],1)
    def test_end_cutoff_and_zero_weights(self):
        o,c,cand,w,order,h,bench=self.fixture(4)
        cand[:]=True;w[:,METHODS.index("kelly_approx"),:]=0
        eq,ret,exp,matched,turnover,fills,cash,gross,observed=simulate(o,c,cand,w,order,h,bench,policies=[("kelly_approx",3,20),("equal",3,20)])
        self.assertEqual(fills[0],0);self.assertEqual(eq[-1,0],BASE_CASH)
        self.assertEqual(fills[1],2)
    def test_covariance_and_simplex(self):
        cov=np.diag([.01,.04,.09])
        rp,mv,err=candidate_alloc(cov,np.array([.001,.002,.003]))
        np.testing.assert_allclose(rp,np.array([1.,.5,1/3])/sum([1,.5,1/3]),atol=1e-6)
        self.assertLess(err,1e-6)
        self.assertAlmostEqual(mv.sum(),1.)
        self.assertTrue(np.all(mv>=0))
        self.assertAlmostEqual(project_simplex(np.array([-3.,5.,1.])).sum(),1.)
    def test_paired_bootstrap(self):
        a=indices(119,6,12);b=indices(119,6,12)
        np.testing.assert_array_equal(a,b)
        self.assertEqual(a.shape,(12,119))
        self.assertTrue(np.all((a>=0)&(a<119)))
        np.testing.assert_array_equal((a[:,1:6]-a[:,:5])%119,np.ones((12,5),int))
if __name__=="__main__":unittest.main()
