import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "kalman_zoo"))
import regime as R  # noqa: E402
import zoo  # noqa: E402


def synthetic(end="2013-12-31", seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2000-01-03", end)
    cols = zoo.ETFS + zoo.SECTORS
    common = rng.standard_normal(len(idx))
    data = {}
    for i, c in enumerate(cols):
        beta = 1.0 if c not in ("TLT", "IEF", "SHY", "AGG", "LQD", "GLD") else -0.2
        data[c] = 100 * np.exp(np.cumsum(0.0002 + 0.008 * (beta * common + 0.7 * rng.standard_normal(len(idx)))))
    px = pd.DataFrame(data, index=idx)
    px.loc[:"2007-04-10", "HYG"] = np.nan
    px.loc[:"2010-06-30", "XLRE"] = np.nan
    px.loc[:"2011-06-30", "XLC"] = np.nan
    px["^IRX"] = 2.0
    px["^TNX"] = 3.0 + np.sin(np.arange(len(idx)) / 300)
    px["^VIX"] = 20 + 5 * np.sin(np.arange(len(idx)) / 50)
    return px


class RegimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = synthetic()
        raw.to_csv("/tmp/rg_a.csv")
        cls.p, cls.aux, cls.cash = zoo.load("/tmp/rg_a.csv")
        cut = pd.Timestamp("2012-03-01")
        shock = raw.copy()
        shock.loc[cut:, zoo.ETFS + zoo.SECTORS] *= np.linspace(1, 3, len(shock.loc[cut:]))[:, None]
        shock.loc[cut:, "^VIX"] = 70
        shock.to_csv("/tmp/rg_b.csv")
        cls.p2, cls.aux2, _ = zoo.load("/tmp/rg_b.csv")
        cls.cut = cut

    def test_hrp_weights_sum_to_one(self):
        cov = self.p[["SPY", "TLT", "GLD", "QQQ"]].pct_change().iloc[-252:].cov()
        w = R.hrp(cov)
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertTrue((w > 0).all())

    def test_bonds_and_equities_split_into_clusters(self):
        eng = R.Engine(self.p, self.aux)
        loc = self.p.index.get_loc(self.p.index[-1])
        lab, _ = R.clusters_at(eng.rets, loc, R.eligible(eng.p, loc))
        self.assertNotEqual(lab["SPY"], lab["TLT"])
        self.assertEqual(lab["SPY"], lab["XLK"])

    def test_hmm_filter_is_causal(self):
        a = R.hmm_filtered(self.p, self.aux, 2, 2011, 2012)
        b = R.hmm_filtered(self.p2, self.aux2, 2, 2011, 2012)
        before = a.index < self.cut
        self.assertTrue(np.allclose(a[before].to_numpy(), b[before].to_numpy(), equal_nan=True))

    def test_rule_regime_causal(self):
        a = R.rule_regime(self.p, self.aux)
        b = R.rule_regime(self.p2, self.aux2)
        before = a.index < self.cut
        pd.testing.assert_series_equal(a[before], b[before])

    def test_engine_decisions_causal(self):
        e1, e2 = R.Engine(self.p, self.aux), R.Engine(self.p2, self.aux2)
        rule1, rule2 = R.rule_regime(self.p, self.aux), R.rule_regime(self.p2, self.aux2)
        for d in [pd.Timestamp("2011-06-30"), pd.Timestamp("2012-02-29")]:
            w1 = e1.scaled(d, 0.5).sort_index()
            w2 = e2.scaled(d, 0.5).sort_index()
            pd.testing.assert_series_equal(w1, w2)
            l1 = e1.learned(d, rule1).sort_index()
            l2 = e2.learned(d, rule2).sort_index()
            pd.testing.assert_series_equal(l1, l2)


if __name__ == "__main__":
    unittest.main()
