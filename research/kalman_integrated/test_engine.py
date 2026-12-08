import unittest
import numpy as np
import pandas as pd
from engine import simulate,gate_rank,make_panel,CASH,SYMBOLS,FAMILIES
from strategy_batch import ALL_COLS

class Contracts(unittest.TestCase):
    def fixture(self):
        o=np.array([[100.,100.],[100.,100.],[110.,90.],[110.,90.],[110.,90.]])
        c=np.array([[100.,100.],[110.,90.],[110.,90.],[110.,90.],[110.,90.]])
        p=np.full((5,2),.4);p[0,0]=.7
        mu=np.full((5,2),.02);v=np.full((5,2),.01);adv=np.full((5,2),1e12)
        stress=np.zeros(5,bool);bench={"SPY":(o[:,0],c[:,0]),"QQQ":(o[:,1],c[:,1])}
        return o,c,p,mu,v,adv,stress,bench
    def test_next_open_fee_and_settlement(self):
        a=self.fixture()
        res=simulate(*a,1,policies=[("prob55","equal",3,"fixed80",20)])
        stake=CASH*.8/3
        fee=.001+.5*.01*np.sqrt(stake/1e12)
        self.assertAlmostEqual(res["equity"][0,0],CASH)
        self.assertAlmostEqual(res["equity"][-1,0],CASH-stake*(1+fee)+stake*1.1*(1-fee),places=7)
        self.assertEqual(res["trades"][0],1)
        self.assertGreaterEqual(res["min_cash"][0],-1e-7)
    def test_risk_budget_reduces_new_exposure(self):
        a=list(self.fixture());a[6][0]=True
        r=simulate(*a,1,policies=[("prob55","equal",3,"fixed80",20),("prob55","equal",3,"regime80_35",20)])
        self.assertLess(r["exposure"][1,1],r["exposure"][1,0])
        self.assertEqual(r["trades"].tolist(),[1,1])
    def test_capacity_and_terminal(self):
        a=list(self.fixture());a[5][:]=100000.;a[2][-2:,:]=.9
        r=simulate(*a,2,policies=[("prob55","equal",3,"fixed80",20)])
        self.assertEqual(r["capacity_limited"][0],1)
        self.assertEqual(r["trades"][0],1)
        self.assertLess(r["exposure"][1,0],.011)
    def test_cost_sensitive_gate(self):
        p=np.array([[.56,.54,.56],[.56,.54,.56]])
        mu=np.array([[.003,.01,-.01],[.003,.01,-.01]])
        v=np.full((2,3),.01);a=np.full((2,3),1e12)
        e,r,w=gate_rank(p,mu,v,a,np.full(2,CASH),np.full(2,3),np.array([.001,.004]),np.array([1,1]),np.array([0,0]))
        np.testing.assert_array_equal(e,[[True,True,False],[False,True,False]])
    def test_close_sales_cannot_create_open_slots(self):
        a=list(self.fixture());a[2][0,:]=.8;a[2][1,:]=.8
        r=simulate(*a,2,policies=[("prob55","equal",1,"fixed80",20)])
        self.assertEqual(r["trades"][0],1)
        self.assertEqual(r["max_held"][0],1)
    def test_future_label_not_required_for_inference(self):
        dates=pd.bdate_range("2014-01-01",periods=550)
        rng=np.random.default_rng(11)
        b={}
        for s in sorted(set(SYMBOLS)|{"SMH","^VIX","HYG","LQD","TLT","GLD"}):
            c=pd.Series(np.exp(np.cumsum(rng.normal(0,.01,len(dates))))*100,index=dates)
            b[s]=pd.DataFrame({"adj_close":c,"adj_open":c*.999,"close":c,"volume":1e6},index=dates)
        p=make_panel(b,4)
        z=p[p.signal_date==dates[-1]]
        self.assertEqual(len(z),len(SYMBOLS));self.assertTrue(z.target.isna().all())
        changed={s:v.copy() for s,v in b.items()}
        for v in changed.values():v.loc[dates[500]:,"adj_close"]*=2
        q=make_panel(changed,4)
        i=["signal_date","symbol"]
        a=p[p.signal_date<dates[500]].set_index(i).sort_index()
        b=q[q.signal_date<dates[500]].set_index(i).sort_index()
        pd.testing.assert_frame_equal(a[ALL_COLS],b[ALL_COLS])
if __name__=="__main__":unittest.main()
