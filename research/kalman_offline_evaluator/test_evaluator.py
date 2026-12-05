import unittest
import numpy as np
import pandas as pd
from evaluator import *

class OfflineContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-01",periods=12)
        self.prices={s:pd.DataFrame({"open":100.,"close":100.},index=self.cal) for s in set(UNIVERSE)|set(ASSETS[1:])}
        self.marks=price_panel(self.prices,self.cal)
    def event(self,s="AAPL",i=0,p=.01,scale=.5,regime="BULL"):
        return dict(symbol=s,signal_date=self.cal[i],entry_date=self.cal[i+1],exit_date=self.cal[i+4],priority=p,scale=scale,signal_regime=regime)
    def test_fixed_signal_stream_across_costs_and_assets(self):
        t=compile_tickets([self.event()],self.cal)
        digest=stream_digest(t,self.cal)
        returns=[]
        for cost in COSTS:
            for asset in ASSETS:
                c,h,_=evaluate(t,self.cal,self.marks,"HALF_BULL",cost,asset)
                self.assertEqual(len(h),1)
                self.assertAlmostEqual(h.entry_notional.iloc[0],10000.)
                self.assertAlmostEqual(h.net_pnl.iloc[0],10000*((1-cost/20000)/(1+cost/20000)-1))
                self.assertEqual(stream_digest(t,self.cal),digest)
                returns.append(c.equity.iloc[-1])
        self.assertGreater(returns[0],returns[-1])
    def test_fixed60_not_reselected_at_lower_execution_cost(self):
        for cost in COSTS:
            t=compile_tickets([self.event(p=.005,scale=.7)],self.cal)
            with self.assertRaisesRegex(ValueError,"fixed60 threshold"):
                evaluate(t,self.cal,self.marks,"COST_VOL_BULL_FIXED60",cost,"STOCKS")
    def test_missing_price_even_on_inactive_day(self):
        self.prices["SMH"].loc[self.cal[-1],"close"]=np.nan
        with self.assertRaisesRegex(ValueError,"incomplete price panel"):
            price_panel(self.prices,self.cal)
    def test_bad_horizon_and_duplicate(self):
        e=self.event()
        with self.assertRaisesRegex(ValueError,"duplicate"):
            compile_tickets([e,e],self.cal)
        e["exit_date"]=self.cal[3]
        with self.assertRaisesRegex(ValueError,"invalid ticket"):
            compile_tickets([e],self.cal)
    def test_bear_size_preserved(self):
        with self.assertRaisesRegex(ValueError,"bear size changed"):
            compile_tickets([self.event(regime="BEAR")],self.cal)
    def test_same_day_exit_does_not_open_slot(self):
        ev=[self.event(s=s,scale=1.) for s in UNIVERSE[:5]]+[self.event(s=UNIVERSE[5],i=3,scale=1.)]
        c,h,sk=evaluate(compile_tickets(ev,self.cal),self.cal,self.marks,"ORIGINAL",20,"STOCKS")
        self.assertEqual(len(h),5);self.assertEqual(sk["max_positions"],1)
        self.assertLessEqual(c.active_positions.max(),5)
    def test_future_marks_do_not_change_ticket_hash_or_entry_amount(self):
        t=compile_tickets([self.event()],self.cal);d=stream_digest(t,self.cal)
        _,a,_=evaluate(t,self.cal,self.marks,"HALF_BULL",20,"STOCKS")
        self.marks["AAPL"]=self.marks["AAPL"].copy()
        self.marks["AAPL"][4,1]=150
        _,b,_=evaluate(t,self.cal,self.marks,"HALF_BULL",20,"STOCKS")
        self.assertEqual(stream_digest(t,self.cal),d)
        self.assertEqual(a.entry_notional.iloc[0],b.entry_notional.iloc[0])
        self.assertGreater(b.net_pnl.iloc[0],a.net_pnl.iloc[0])
if __name__=="__main__":unittest.main()
