import os
import sys
import unittest

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import v4 as V  # noqa: E402


def fr(values, dates, lag):
    idx = pd.DatetimeIndex(dates)
    return pd.DataFrame({"first_value": values, "latest_value": values,
                         "first_public": idx + pd.Timedelta(days=lag),
                         "assumed_lag": True, "n_vintages": 1, "release_delay_days": lag}, index=idx)


def make_pit(n_days=1500, seed=0, cut=None):
    rng = np.random.default_rng(seed)
    d = pd.bdate_range("2008-01-01", periods=n_days)
    w = pd.date_range("2008-01-04", periods=n_days // 5, freq="W-FRI")
    m = pd.date_range("2008-01-01", periods=n_days // 21, freq="MS")
    firsts = {
        "T10Y3M": fr(rng.normal(1, 1, len(d)), d, 1),
        "BAA10Y": fr(2 + rng.normal(0, .1, len(d)).cumsum() * .1, d, 1),
        "DFII10": fr(1 + rng.normal(0, .05, len(d)).cumsum(), d, 1),
        "DTWEXBGS": fr(100 * np.exp(rng.normal(0, .003, len(d)).cumsum()), d, 1),
        "USEPUINDXD": fr(np.abs(100 + rng.normal(0, 30, len(d))), d, 1),
        "NFCI": fr(rng.normal(0, .3, len(w)), w, 5),
        "ICSA": fr(np.abs(300000 + rng.normal(0, 20000, len(w))), w, 5),
        "UNRATE": fr(5 + rng.normal(0, .1, len(m)).cumsum(), m, 34),
    }
    trade = pd.Series(np.abs(100 + rng.normal(0, 40, len(m))), index=m + pd.offsets.MonthEnd(0))
    if cut is not None:
        firsts = {k: v[v.index <= cut] for k, v in firsts.items()}
        trade = trade[trade.index <= cut]
    return V.PIT(firsts, trade)


class Causality(unittest.TestCase):
    def test_signals_unchanged_by_future_data(self):
        full = make_pit()
        d = pd.Timestamp("2012-06-29")
        trunc = make_pit(cut=d)
        for n in V.NEW_SIGNALS:
            self.assertEqual(V.signal_at(full, n, d), V.signal_at(trunc, n, d), n)

    def test_hist_respects_public_date(self):
        p = make_pit()
        d = pd.Timestamp("2012-03-15")
        u = p.hist("UNRATE", d)
        self.assertTrue((u.index + pd.Timedelta(days=34) <= d).all())
        t = p.hist("TRADE", d)
        self.assertTrue((t.index + pd.offsets.MonthEnd(1) <= d).all())
        self.assertLess(t.index.max(), pd.Timestamp("2012-03-01"))

    def test_insufficient_history_is_none(self):
        p = make_pit()
        self.assertIsNone(V.signal_at(p, "v4_epu", pd.Timestamp("2008-06-30")))


class Portfolios(unittest.TestCase):
    def test_vote_and_switch(self):
        idx = pd.bdate_range("2015-01-01", periods=400)
        prices = pd.DataFrame(100.0, index=idx, columns=["SPY", "IEF", "QQQ", "TLT", "GLD"])
        dates = [idx[300], idx[350]]
        t = pd.DataFrame({"a": [True, None], "b": [False, True]}, index=dates)
        w = V.vote_from(prices, t)
        self.assertAlmostEqual(w.loc[idx[300], "SPY"], .5)
        self.assertAlmostEqual(w.loc[idx[350], "SPY"], 1.0)
        s = V.switch_from(prices, pd.Series({idx[300]: False, idx[350]: None}))
        self.assertEqual(s.loc[idx[300], "IEF"], 1.0)
        self.assertEqual(s.loc[idx[350], "SPY"], 1.0)

    def test_tech_strategies_weights_valid(self):
        rng = np.random.default_rng(3)
        idx = pd.bdate_range("2012-01-01", periods=900)
        cols = V.Z.ETFS + V.Z.SECTORS
        prices = pd.DataFrame(100 * np.exp(rng.normal(0, .01, (900, len(cols))).cumsum(0)), index=idx, columns=cols)
        S = V.tech_strategies(prices)
        for k, w in S.items():
            self.assertTrue((w.sum(1) <= 1 + 1e-9).all(), k)
            self.assertTrue((w >= 0).all().all(), k)
        # causal: weights at a date unchanged when later prices are dropped
        cut = V.tech_strategies(prices.iloc[:700])
        d = cut["tech_macd_core4"].index[-2]
        self.assertTrue(np.allclose(cut["tech_macd_core4"].loc[d], S["tech_macd_core4"].loc[d]))
        self.assertTrue(np.allclose(cut["tech_rsi_core4"].loc[d], S["tech_rsi_core4"].loc[d]))


if __name__ == "__main__":
    unittest.main()
