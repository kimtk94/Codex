import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kx3 as K3  # noqa: E402
from test_kx import synth  # noqa: E402


def data(n=1400, seed=0):
    prices, cash = synth(n, seed)
    rng = np.random.default_rng(seed + 1)
    idx = prices.index
    aux = pd.DataFrame({"^TNX": 4 + rng.normal(0, .05, n).cumsum() * .1,
                        "^IRX": 2 + rng.normal(0, .05, n).cumsum() * .1,
                        "^VIX": 18 * np.exp(rng.normal(0, .03, n).cumsum() * .2)}, index=idx)
    return prices, aux


class Kalman(unittest.TestCase):
    def test_local_level_is_causal(self):
        x = np.random.default_rng(1).normal(size=(50, 2))
        a = K3.local_level(x)
        x2 = x.copy(); x2[30:] += 5
        np.testing.assert_allclose(a[:30], K3.local_level(x2)[:30])


class Causality(unittest.TestCase):
    def test_future_prices_do_not_change_past_forecasts(self):
        prices, aux = data(2000)
        f1 = K3.run_forecasts(prices, aux)
        cut = prices.index[1700]
        p2 = prices.copy()
        p2.loc[prices.index > cut] *= 1.3
        a2 = aux.copy(); a2.loc[aux.index > cut] += 1.0
        f2 = K3.run_forecasts(p2, a2)
        cols = K3.SINGLE + ["hist", "eq", "dmspe"]
        a = f1[f1["date"] <= cut].set_index(["date", "asset"])[cols].sort_index()
        b = f2[f2["date"] <= cut].set_index(["date", "asset"])[cols].sort_index()
        self.assertGreater(len(a), 20)
        pd.testing.assert_frame_equal(a, b)

    def test_training_labels_are_matured(self):
        prices, aux = data()
        f = K3.run_forecasts(prices, aux)
        idx = prices.index
        dates = K3.forecast_dates(prices)
        r = f[f["asset"] == "SPY"].sort_values("date").iloc[0]
        d = r["date"]
        matured = [p for p in dates if p <= d and idx.get_loc(p) + K3.H + 1 <= idx.get_loc(d)]
        self.assertEqual(r["n_train"], len(matured))


class Signal(unittest.TestCase):
    def test_recovers_planted_predictability(self):
        rng = np.random.default_rng(3)
        n, p = 200, 10
        X = rng.normal(size=(n, p))
        y = 0.8 * X[:, 0] + rng.normal(0, .5, n)
        y_tr = y.copy(); y_tr[-1] = np.nan
        out = K3.fit_predict(X, np.isfinite(y_tr), y_tr)
        for m in ("ridge", "pls2"):
            self.assertLess(abs(out[m] - 0.8 * X[-1, 0]), 0.6, m)


if __name__ == "__main__":
    unittest.main()
