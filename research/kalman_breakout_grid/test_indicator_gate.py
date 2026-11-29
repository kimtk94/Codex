import unittest
from baseline import Tick
from indicator_gate import indicators, prior_features, passes, paired, RULES


class IndicatorGateTests(unittest.TestCase):
    def test_flat(self):
        f = indicators([[100]*4 for _ in range(34)])
        self.assertEqual(f, dict(macd=0., hist=0., rsi=50., adx=0.))

    def test_monotonic(self):
        f = indicators([[100+i]*4 for i in range(34)])
        self.assertAlmostEqual(f["rsi"], 100)
        self.assertAlmostEqual(f["adx"], 100)
        self.assertGreater(f["macd"], 0)

    def test_causal_and_gap(self):
        ticks = [Tick(i*60, 100+i, 100.01+i) for i in range(60)]
        features = prior_features(ticks)
        self.assertNotIn(33, features)
        self.assertIn(34, features)
        changed = [t if t.ts < 40*60 else Tick(t.ts, t.bid*2, t.ask*2) for t in ticks]
        self.assertEqual(features[40], prior_features(changed)[40])
        self.assertNotIn(40, prior_features([t for t in ticks if t.ts != 30*60]))

    def test_individual_and_combination(self):
        f = dict(macd=1., hist=.2, rsi=65., adx=20.)
        self.assertTrue(passes("macd", f, 1.))
        self.assertTrue(passes("rsi", f, 1.))
        self.assertFalse(passes("adx", f, 3.))
        self.assertFalse(passes("all", f, 3.))
        self.assertFalse(passes("cost2_macd", f, 1.))
        self.assertTrue(passes("cost2_macd", f, 3.))

    def test_equal_opportunity(self):
        ticks = [Tick(i*60+j*10, 100., 100.001) for i in range(60) for j in range(6)]
        results = paired(ticks)
        self.assertEqual(len(results), 2*len(RULES))
        self.assertEqual(len({r["warmup"] for r in results}), 1)
        self.assertTrue(all(r["status"] == "NO_PLACEMENT" for r in results if r["rule"] != "control"))


if __name__ == "__main__":
    unittest.main()
