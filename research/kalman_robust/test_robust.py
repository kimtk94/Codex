import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import robust as R  # noqa: E402


def synth(n=1400, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2004-01-01", periods=n)
    cols = R.Z.ETFS + R.Z.SECTORS
    prices = pd.DataFrame(100 * np.exp(rng.normal(.0003, .01, (n, len(cols))).cumsum(0)), index=idx, columns=cols)
    aux = pd.DataFrame({"^IRX": 2 + rng.normal(0, .05, n).cumsum() * .1,
                        "^TNX": 3 + rng.normal(0, .05, n).cumsum() * .1,
                        "^VIX": np.abs(18 + rng.normal(0, 1, n).cumsum() * .3)}, index=idx)
    cash = (aux["^IRX"] / 100 / 252).shift(1).fillna(0.0)
    return prices, aux, cash


class Robust(unittest.TestCase):
    def setUp(self):
        self.p, self.a, self.c = synth()

    def test_base_matches_zoo_candidate(self):
        S = R.Z.strategies(self.p, self.a, self.c)
        zoo = S["combo_trend_macro_riskparity"]
        dates = R.decision_dates(self.p.index, 0)
        mine = R.blend(self.p, R.components(self.p, self.a, R.BASE, dates), R.BASE["wts"])
        common = [d for d in mine.index if d in zoo.index][3:]
        self.assertGreater(len(common), 40)
        diff = (mine.loc[common] - zoo.loc[common, mine.columns]).abs().to_numpy().max()
        self.assertLess(diff, 1e-9)

    def test_causal_truncation(self):
        dates = R.decision_dates(self.p.index, 0)
        full = R.blend(self.p, R.components(self.p, self.a, R.BASE, dates), R.BASE["wts"])
        cut_at = self.p.index[1100]
        p2, a2 = self.p.loc[:cut_at], self.a.loc[:cut_at]
        d2 = R.decision_dates(p2.index, 0)[:-1]   # drop the partial-month last date
        part = R.blend(p2, R.components(p2, a2, R.BASE, d2), R.BASE["wts"])
        self.assertTrue(np.allclose(part.to_numpy(), full.loc[part.index].to_numpy()))

    def test_offset_and_delay(self):
        d0 = R.decision_dates(self.p.index, 0)
        d5 = R.decision_dates(self.p.index, 5)
        self.assertTrue(all(self.p.index.get_loc(a) - self.p.index.get_loc(b) == 5
                            for a, b in zip(d0[-10:], d5[-10:])))
        base = R.run(self.p, self.a, self.c, R.BASE, start="2005-06-01")
        late = R.run(self.p, self.a, self.c, {**R.BASE, "delay": 1}, start="2005-06-01")
        self.assertGreater(len(base), 500)
        j = base["ret"].align(late["ret"], join="inner")
        self.assertFalse(np.allclose(j[0].astype(float), j[1].astype(float)))

    def test_paper_weights_sum(self):
        pw = R.paper(self.p, self.a)
        for v in pw.values():
            self.assertAlmostEqual(sum(v["blend"].values()) + v["cash_tbill"], 1.0, places=3)
            self.assertTrue(all(x >= 0 for x in v["blend"].values()))


if __name__ == "__main__":
    unittest.main()
