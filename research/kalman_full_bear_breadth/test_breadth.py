"""Small deterministic contracts for the full-breadth diagnostics."""
import unittest
import numpy as np
import pandas as pd
from breadth import weight_sets, weighted, block_contrasts

class BreadthContracts(unittest.TestCase):
    def test_counts_and_caps(self):
        old=np.array([0,1,3,1])
        full=np.array([0,4,7,2])
        w=weight_sets(old,full,5)
        self.assertEqual(w["FULL_CAP3"].tolist(),[0,3,3,2])
        self.assertEqual(w["FULL_CAPACITY"].tolist(),[0,4,5,2])
        self.assertEqual(w["OLD_DATE"].tolist(),[0,1,1,1])
        self.assertEqual(w["MARKET_DATE"].tolist(),[1,1,1,1])
    def test_equal_ticket_notional_invariant_to_scale(self):
        net=np.array([.01,-.02,.04])
        w=np.array([1,2,3])
        self.assertAlmostEqual(weighted(net,w),weighted(net,w*100))
        self.assertAlmostEqual(weighted(net,w),.015)
    def test_invalid_weights_fail_closed(self):
        for w in (np.array([0,0]),np.array([1,-1]),np.array([1,np.nan])):
            with self.assertRaises(ValueError):
                weighted(np.array([.1,.2]),w)
    def test_identical_weights_paired_difference_zero(self):
        cal=pd.bdate_range("2024-01-01",periods=40)
        days=cal[[1,4,8,21,24]]
        w=weight_sets(np.ones(5,dtype=int),np.ones(5,dtype=int),5)
        out=block_contrasts(np.array([.01,.02,-.01,.03,.00]),w,days,cal,[days[:2],days[2:]])
        for v in out.values():
            self.assertEqual(v["delta"],0)
            self.assertEqual(v["p025_p50_p975"],[0,0,0])

if __name__=="__main__":
    unittest.main()
