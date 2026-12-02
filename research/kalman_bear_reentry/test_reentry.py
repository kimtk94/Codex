"""Deterministic research-only candidate spacing contracts."""
import unittest
import numpy as np
import pandas as pd
from reentry import select_candidates,streak_first,paired_difference

class ReentryContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-01",periods=45)
        self.rows=pd.DataFrame([dict(symbol="A",signal_date=self.cal[i],exit_date=self.cal[i+4],gross_return=i*.001)
                                for i in range(12)])
    def test_original_strict_after_exit(self):
        self.assertEqual(select_candidates(self.rows,self.cal,0).index.tolist(),[0,4,8])
        self.assertEqual(select_candidates(self.rows,self.cal,1).index.tolist(),[0,5,10])
        self.assertEqual(select_candidates(self.rows,self.cal,2).index.tolist(),[0,6])
        self.assertEqual(select_candidates(self.rows,self.cal,10).index.tolist(),[0])
    def test_spacing_independent_of_outcome(self):
        x=self.rows.copy()
        x["gross_return"]=-x["gross_return"]*100
        self.assertEqual(select_candidates(x,self.cal,1).index.tolist(),
                         select_candidates(self.rows,self.cal,1).index.tolist())
    def test_streak_and_symbol_separation(self):
        x=self.rows.iloc[[0,1,3,4,7]].copy()
        y=x.iloc[:2].copy();y["symbol"]="B";y.index=[20,21]
        z=pd.concat([x,y])
        self.assertEqual(streak_first(z,self.cal).index.tolist(),[0,3,7,20])
    def test_invalid_spacing(self):
        with self.assertRaises(ValueError):
            select_candidates(self.rows,self.cal,-1)
        x=self.rows.copy();x.loc[0,"exit_date"]=self.cal[3]
        with self.assertRaises(ValueError):
            select_candidates(x,self.cal,1)
    def test_identical_groups_paired_difference_zero(self):
        n=len(self.rows);a=np.ones(n,dtype=bool)
        v=paired_difference(self.rows,self.rows.gross_return.to_numpy(),a,a,self.cal)
        self.assertEqual(v["delta"],0.)
        self.assertEqual(v["p025_p50_p975"],[0.,0.,0.])
        self.assertEqual(v["same_date_mean_difference"],0.)

if __name__=="__main__":
    unittest.main()
