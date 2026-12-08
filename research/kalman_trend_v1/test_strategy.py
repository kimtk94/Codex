import math
import unittest

import numpy as np
import pandas as pd

from strategy import (Config, backtest, hp_lambda, kalman_slope, metrics,
                      static_weights, target_weights)


def synthetic(n=900, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2005-01-03", periods=n)
    drift = {"SPY": 0.0005, "QQQ": 0.0006, "TLT": -0.0004, "GLD": 0.0001}
    vol = {"SPY": 0.01, "QQQ": 0.013, "TLT": 0.008, "GLD": 0.009}
    data = {s: 100 * np.exp(np.cumsum(drift[s] + vol[s] * rng.standard_normal(n)))
            for s in drift}
    return pd.DataFrame(data, index=idx)


class KalmanTests(unittest.TestCase):
    def test_lambda_monotone(self):
        self.assertGreater(hp_lambda(504), hp_lambda(252))
        self.assertGreater(hp_lambda(252), hp_lambda(126))

    def test_slope_sign_on_clean_trends(self):
        idx = pd.bdate_range("2010-01-01", periods=600)
        up = pd.Series(np.linspace(0, 1, 600), index=idx)
        self.assertGreater(kalman_slope(up).iloc[-1], 0)
        self.assertLess(kalman_slope(-up).iloc[-1], 0)

    def test_frame_matches_scalar(self):
        lp = np.log(synthetic())
        lp.iloc[:100, 2] = np.nan
        lp.iloc[300:305, 1] = np.nan
        from strategy import kalman_slope_frame
        a = kalman_slope_frame(lp)
        for c in lp.columns:
            self.assertTrue(np.allclose(a[c].to_numpy(), kalman_slope(lp[c]).to_numpy(), equal_nan=True))

    def test_causal_no_lookahead(self):
        p = np.log(synthetic()["SPY"])
        full = kalman_slope(p)
        cut = kalman_slope(p.iloc[:500])
        self.assertTrue(np.allclose(full.iloc[:500].to_numpy(), cut.to_numpy()))

    def test_future_shock_does_not_change_past_weights(self):
        prices = synthetic()
        shocked = prices.copy()
        shocked.iloc[700:] *= 3.0
        a = target_weights(prices, Config())
        b = target_weights(shocked, Config())
        cutoff = prices.index[699]
        self.assertTrue(np.allclose(a.loc[:cutoff].to_numpy(), b.loc[:cutoff].to_numpy()))


class PortfolioTests(unittest.TestCase):
    def test_weights_long_only_and_capped(self):
        w = target_weights(synthetic(), Config())
        self.assertTrue((w >= 0).all().all())
        self.assertTrue((w.sum(axis=1) <= 1.0 + 1e-9).all())

    def test_buy_hold_matches_asset(self):
        prices = synthetic()
        daily = backtest(prices, static_weights(prices, {"SPY": 1.0}), 0.0)
        # Trade happens day after first month end; then returns equal SPY's.
        start = daily.index[1]
        spy = prices["SPY"].pct_change().loc[start:]
        self.assertTrue(np.allclose(daily["ret"].loc[start:].to_numpy(), spy.to_numpy()))

    def test_costs_reduce_return(self):
        prices = synthetic()
        dec = target_weights(prices, Config())
        a = (1 + backtest(prices, dec, 0.0)["ret"]).prod()
        b = (1 + backtest(prices, dec, 25.0)["ret"]).prod()
        self.assertLess(b, a)

    def test_metrics_drawdown(self):
        idx = pd.bdate_range("2020-01-01", periods=4)
        d = pd.DataFrame({"ret": [0.0, 0.1, -0.5, 0.2], "turnover": 0.0, "gross": 1.0}, index=idx)
        m = metrics(d, "2020-01-01")
        self.assertAlmostEqual(m["max_drawdown"], -0.5)


if __name__ == "__main__":
    unittest.main()
