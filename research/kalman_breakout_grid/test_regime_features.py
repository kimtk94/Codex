import math
import unittest
from baseline import Tick
from regime_features import features, prior_features, hurst_rms
from warmup_sensitivity import fixture

def bars(values):
    return [[v,v,v,v] for v in values]

class RegimeFeatureTests(unittest.TestCase):
    def test_flat_undefined(self):
        f=features(bars([100.]*120))
        self.assertEqual(f["er20"],0)
        self.assertEqual(f["bbw20"],0)
        self.assertEqual(f["rv20_bps"],0)
        self.assertIsNone(f["chop14"])
        self.assertIsNone(f["hurst_rms120"])
        self.assertIsNone(f["rv_ratio20_60"])

    def test_monotonic(self):
        f=features(bars([100*math.exp(i*.001) for i in range(120)]))
        self.assertAlmostEqual(f["er20"],1.)
        self.assertAlmostEqual(f["hurst_rms120"],1.,places=8)
        self.assertAlmostEqual(f["rv_ratio20_60"],1.,places=8)
        self.assertLess(f["chop14"],4)
        self.assertGreater(f["kalman_slope_bps"],0)

    def test_oscillation(self):
        f=features(bars([100+(-1)**i for i in range(120)]))
        self.assertEqual(f["er20"],0.)
        self.assertGreater(f["chop14"],90)
        self.assertIsNone(f["hurst_rms120"])

    def test_scale_invariance(self):
        v=[100+i*.01+.2*math.sin(i) for i in range(120)]
        a,b=features(bars(v)),features(bars([x*100 for x in v]))
        for k in a:
            self.assertAlmostEqual(a[k],b[k],places=8)

    def test_short_history(self):
        self.assertIsNone(features(bars([100]*20)))
        f=features(bars([100+i for i in range(34)]))
        self.assertIsNone(f["hurst_rms120"])
        self.assertIsNone(f["rv60_bps"])

    def test_causal_gap(self):
        parts,_=fixture("reversal")
        t=[x for part in parts for x in part]
        f=prior_features(t)
        m=int(t[390].ts//60)
        changed=[x if x.ts<m*60 else Tick(x.ts,x.bid*1.1,x.ask*1.1) for x in t]
        self.assertEqual(f[m],prior_features(changed)[m])
        g=prior_features([x for x in t if int(x.ts//60)!=m-1])
        self.assertNotIn(m,g)

    def test_invalid_quotes(self):
        with self.assertRaises(ValueError):
            prior_features([Tick(0,101,100)])
        with self.assertRaises(ValueError):
            prior_features([Tick(60,100,101),Tick(0,100,101)])

if __name__=="__main__":
    unittest.main()
