"""Research-only risk-budget contracts."""
import unittest
import numpy as np
import pandas as pd
from risk_budget import cost_gate,vol_scale,simulate,exposure_match,row_metrics

class RiskBudgetContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-01",periods=20)
        self.marks={s:np.full((20,2),100.) for s in ("AAPL","NVDA","AMD")}
    def event(self,s,i=0,p=1.,regime="BULL",scale=1.):
        return dict(symbol=s,signal_date=self.cal[i],entry_date=self.cal[i+1],
                    exit_date=self.cal[i+4],priority=p,signal_regime=regime,scale=scale)
    def test_incremental_cost_gate(self):
        p=pd.Series([-.001,0.,.001,.002,.003,.006,.007])
        self.assertEqual(cost_gate(p,20).tolist(),[False,False,True,True,True,True,True])
        self.assertEqual(cost_gate(p,40).tolist(),[False,False,False,False,True,True,True])
        self.assertEqual(cost_gate(p,80).tolist(),[False,False,False,False,False,False,True])
    def test_asof_volatility_scale_no_leverage(self):
        self.assertEqual(vol_scale(1.,2.),1.)
        self.assertEqual(vol_scale(4.,2.),.5)
        for x in (0.,-1.,np.nan,np.inf):
            with self.assertRaises(ValueError):
                vol_scale(x,2.)
    def test_half_bull_preserves_bear_ticket_size(self):
        events=[self.event("AAPL",0,regime="BULL",scale=.5),
                self.event("AMD",0,regime="BEAR")]
        c,h,_=simulate(events,self.marks,self.cal,2,20)
        z=h.set_index("symbol")
        self.assertAlmostEqual(z.at["AAPL","entry_notional"],25000.)
        self.assertAlmostEqual(z.at["AMD","entry_notional"],50000.)
        self.assertTrue(c.cash.ge(-1e-6).all())
        self.assertAlmostEqual(h.net_pnl.sum(),c.equity.iloc[-1]-100000.)
    def test_four_name_cap_and_bear_exemption(self):
        e=[self.event("NVDA",p=3.),self.event("AMD",p=2.),self.event("AAPL",p=1.)]
        _,h,s=simulate(e,self.marks,self.cal,3,20,semi_cap=1)
        self.assertEqual(set(h.symbol),{"NVDA","AAPL"})
        self.assertEqual(s["semi_cap"],1)
        e[1]["signal_regime"]="BEAR"
        _,h,s=simulate(e,self.marks,self.cal,3,20,semi_cap=1)
        self.assertEqual(set(h.symbol),{"NVDA","AMD","AAPL"})
        self.assertEqual(s["semi_cap"],0)
    def test_no_close_proceeds_at_open(self):
        e=[self.event("AAPL",0),self.event("AMD",3)]
        _,h,s=simulate(e,self.marks,self.cal,1,20)
        self.assertEqual(h.symbol.tolist(),["AAPL"])
        self.assertEqual(s["max_positions"],1)
    def test_retrospective_exposure_match(self):
        e=[self.event("AAPL",0),self.event("NVDA",5)]
        base,_,_=simulate(e,self.marks,self.cal,2,20,.4)
        c,h,s,k,err=exposure_match(e,self.marks,self.cal,2,20,base.gross_exposure.mean())
        self.assertLess(abs(err),1e-6)
        self.assertAlmostEqual(k,.4,places=5)
        self.assertEqual(len(h),2)
        self.assertGreater(row_metrics(c,h)["fees"],0.)
if __name__=="__main__":
    unittest.main()
