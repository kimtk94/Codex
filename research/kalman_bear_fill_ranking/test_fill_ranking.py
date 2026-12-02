"""Research-only contracts for actual-fill spacing and ranking controls."""
import unittest
from types import SimpleNamespace
import numpy as np
import pandas as pd
from fill_ranking import simulate,fillkeys,compare_ledgers,candidate_gap1,score_delta,rank_value

class FillRankingContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-01",periods=20)
        self.marks={"A":np.full((20,2),100.),"B":np.full((20,2),100.)}
    def event(self,s,i,p=1.):
        return dict(symbol=s,signal_date=self.cal[i],entry_date=self.cal[i+1],
                    exit_date=self.cal[i+4],priority=p)
    def test_rejected_candidate_does_not_trigger_actual_cooldown(self):
        e=[self.event("A",0,2.),self.event("B",0),self.event("B",4)]
        _,h,sk=simulate(e,self.marks,self.cal,1,20,gap=1)
        self.assertEqual(h.symbol.tolist(),["A","B"])
        self.assertEqual(h.signal_date.tolist(),[self.cal[0],self.cal[4]])
        self.assertEqual(sk["max_positions"],1)
        f=pd.DataFrame(e)
        retained=candidate_gap1(f,self.cal)
        _,h2,_=simulate(retained.to_dict("records"),self.marks,self.cal,1,20)
        self.assertEqual(h2.symbol.tolist(),["A"])
    def test_actual_exit_gap_and_zero_parity(self):
        e=[self.event("A",0),self.event("A",4),self.event("A",5)]
        c,h,_=simulate(e,self.marks,self.cal,1,20)
        z,zh,_=simulate(e,self.marks,self.cal,1,20,gap=0)
        self.assertEqual(compare_ledgers(c,z,h,zh),0.)
        _,g,sk=simulate(e,self.marks,self.cal,1,20,gap=1)
        self.assertEqual(g.signal_date.tolist(),[self.cal[0],self.cal[5]])
        self.assertEqual(sk["cooldown"],1)
    def test_same_day_close_does_not_fund_open(self):
        e=[self.event("A",0),self.event("B",3)]
        _,h,sk=simulate(e,self.marks,self.cal,1,20,gap=0)
        self.assertEqual(h.symbol.tolist(),["A"])
        self.assertEqual(sk["max_positions"],1)
    def test_delta_uses_adjacent_calendar_only(self):
        t=pd.DataFrame({"prob":[.6,.7,.8]},index=self.cal[[0,2,3]])
        v=score_delta(t,self.cal)
        self.assertTrue(np.isnan(v.iloc[0]))
        self.assertTrue(np.isnan(v.iloc[1]))
        self.assertAlmostEqual(v.iloc[2],.1)
    def test_rank_only_fixed_signal_fields(self):
        x=SimpleNamespace(probability=.8,delta1=.1,natr14=4.,gross_return=-.9)
        y=SimpleNamespace(probability=.8,delta1=.1,natr14=4.,gross_return=1.)
        for kind in ("SCORE","DELTA1","LOW_NATR","ALPHABET"):
            self.assertEqual(rank_value(x,kind),rank_value(y,kind))
        self.assertEqual(rank_value(x,"LOW_NATR"),-4.)
        x.delta1=np.nan
        self.assertLess(rank_value(x,"DELTA1"),-1000.)
    def test_ledger_comparison_fails_closed(self):
        e=[self.event("A",0)]
        c,h,_=simulate(e,self.marks,self.cal,1,20)
        z=c.copy();z.loc[self.cal[2],"equity"]+=1.
        with self.assertRaises(ValueError):
            compare_ledgers(c,z,h,h)
if __name__=="__main__":
    unittest.main()
