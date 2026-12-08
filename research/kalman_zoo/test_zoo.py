import unittest

import numpy as np
import pandas as pd

import zoo


def synthetic(seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2003-01-01", "2019-12-31")
    cols = zoo.ETFS + zoo.SECTORS
    px = pd.DataFrame(100 * np.exp(np.cumsum(0.0003 + 0.01 * rng.standard_normal((len(idx), len(cols))), axis=0)),
                      index=idx, columns=cols)
    px.loc[:"2007-04-10", "HYG"] = np.nan
    px.loc[:"2015-10-07", "XLRE"] = np.nan
    px.loc[:"2018-06-18", "XLC"] = np.nan
    px["^IRX"] = 2.0
    px["^TNX"] = 3.0 + np.sin(np.arange(len(idx)) / 300)
    px["^VIX"] = 20 + 5 * np.sin(np.arange(len(idx)) / 50)
    return px


class ZooTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = synthetic()
        cls.raw.to_csv("/tmp/zoo_syn.csv")
        cls.p, cls.aux, cls.cash = zoo.load("/tmp/zoo_syn.csv")
        cls.S = zoo.strategies(cls.p, cls.aux, cls.cash)

    def test_weights_valid(self):
        for k, d in self.S.items():
            self.assertTrue((d >= -1e-12).all().all(), k)
            self.assertTrue((d.sum(axis=1) <= 1 + 1e-9).all(), k)

    def test_future_shock_cannot_change_past_decisions(self):
        raw = self.raw.copy()
        cut = pd.Timestamp("2012-06-01")
        raw.loc[cut:, zoo.ETFS + zoo.SECTORS] *= 4.0
        raw.loc[cut:, "^VIX"] = 80
        raw.loc[cut:, "^TNX"] = -1
        raw.to_csv("/tmp/zoo_shock.csv")
        p, a, c = zoo.load("/tmp/zoo_shock.csv")
        S2 = zoo.strategies(p, a, c)
        for k in self.S:
            x = self.S[k].loc[: cut - pd.Timedelta(days=1)]
            y = S2[k].loc[: cut - pd.Timedelta(days=1)]
            self.assertTrue(np.allclose(x.to_numpy(), y.to_numpy()), k)

    def test_late_listing_not_used(self):
        rot = self.S["sector_top3_12_1"]
        self.assertTrue((rot.loc[:"2019-05-31", "XLC"] == 0).all())
        self.assertTrue((self.S["riskparity_ext13"].loc[:"2008-02-29", "HYG"] == 0).all())

    def test_turn_of_month_holds_four_sessions(self):
        from strategy import backtest
        dec = self.S["season_turn_of_month"]
        daily = backtest(self.p, dec, 0.0, self.cash * 0)
        invested = daily["gross"].loc["2011-01-01":"2011-12-31"]
        # invested at close on days L-1, L, F1, F2 -> four held return days per month
        per_month = invested.groupby(invested.index.to_period("M")).apply(lambda s: int((s > 0).sum()))
        self.assertTrue((per_month == 4).all(), per_month.to_dict())

    def test_reality_check_noise_not_significant(self):
        rng = np.random.default_rng(1)
        ex = pd.DataFrame(rng.normal(0, 0.02, (180, 20)))
        p, _ = zoo.reality_check(ex, draws=500)
        self.assertGreater(p, 0.05)


if __name__ == "__main__":
    unittest.main()
