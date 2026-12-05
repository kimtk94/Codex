import unittest
from regime_audit import ranks,rho,classify,audit,synthetic
from regime_features import NAMES

class RegimeAuditTests(unittest.TestCase):
    def test_ties(self):
        self.assertEqual(ranks([2,1,2,3]),[2.5,1,2.5,4])
    def test_correlation(self):
        self.assertAlmostEqual(rho([(i,2*i) for i in range(20)]),1)
        self.assertAlmostEqual(rho([(i,-i) for i in range(20)]),-1)
        self.assertIsNone(rho([(i,1) for i in range(20)]))
        self.assertIsNone(rho([(i,i) for i in range(19)]))
    def test_missing_is_not_range(self):
        f=dict(er20=0,chop14=None,kalman_slope_bps=0,rv_ratio20_60=None)
        self.assertEqual(classify(f),("HOLD_UNDEFINED","HOLD_UNDEFINED"))
    def test_fixed_labels(self):
        f=dict(er20=.8,chop14=30,kalman_slope_bps=1,rv_ratio20_60=1.3)
        self.assertEqual(classify(f),("TREND_UP","EXPANSION"))
        f.update(kalman_slope_bps=-1)
        self.assertEqual(classify(f),("TREND_DOWN","EXPANSION"))
        f.update(er20=.2,chop14=60,rv_ratio20_60=.7)
        self.assertEqual(classify(f),("RANGE","CONTRACTION"))
    def test_pairwise_missing_and_constant(self):
        seq={i:dict.fromkeys(NAMES,None) for i in range(30)}
        for i,f in seq.items():
            f.update(er20=i/30,chop14=i,kalman_slope_bps=0)
        v=audit(seq)
        self.assertEqual(v["coverage"]["kalman_slope_bps"]["status"],"CONSTANT")
        self.assertEqual(v["coverage"]["hurst_rms120"]["status"],"UNAVAILABLE")
        self.assertEqual(v["pairs"][0]["status"],"REDUNDANCY_CANDIDATE")
        self.assertEqual(sum(v["trend"].values()),30)
        self.assertEqual(v["volatility"],{"HOLD_UNDEFINED":30})
    def test_synthetic_accounting(self):
        for row in synthetic()["cases"].values():
            self.assertEqual(sum(row["trend"].values()),row["minutes"])
            self.assertEqual(sum(row["volatility"].values()),row["minutes"])
            self.assertEqual(len(row["pairs"]),45)
if __name__=="__main__":
    unittest.main()
