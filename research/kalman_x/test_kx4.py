import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kx4 as K4  # noqa: E402
from test_kx3 import data  # noqa: E402


class Causality(unittest.TestCase):
    def test_future_prices_do_not_change_past_forecasts(self):
        prices, aux = data(2000)
        f1 = K4.run_forecasts4(prices, aux)
        cut = prices.index[1700]
        p2 = prices.copy(); p2.loc[prices.index > cut] *= 1.3
        a2 = aux.copy(); a2.loc[aux.index > cut] += 1.0
        f2 = K4.run_forecasts4(p2, a2)
        cols = K4.MODELS
        a = f1[f1["date"] <= cut].set_index(["date", "asset"])[cols].sort_index()
        b = f2[f2["date"] <= cut].set_index(["date", "asset"])[cols].sort_index()
        self.assertGreater(len(a), 20)
        pd.testing.assert_frame_equal(a, b)


class Methods(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(7)
        self.n, p = 240, 30
        self.cols = [f"x{j}" for j in range(p)]
        self.cols[0] = "curve"
        self.X = rng.normal(size=(self.n, p))
        self.y = 0.02 * self.X[:, 0] + rng.normal(0, .01, self.n)

    def test_enet_selects_sparse_and_keeps_signal(self):
        out = K4.fit_predict4(self.X[:-1], self.y[:-1], self.X[-1], self.cols, "SPY")
        self.assertLess(out["enet_nsel"], 15)
        self.assertGreater(out["enet_nsel"], 0)
        truth = 0.02 * self.X[-1, 0]
        self.assertLess(abs(out["enet"] - truth), 0.01)
        self.assertLess(abs(out["econ5"] - truth), 0.01)

    def test_uni_ct_is_floored_combination(self):
        out = K4.fit_predict4(self.X[:-1], self.y[:-1], self.X[-1], self.cols, "SPY")
        self.assertGreaterEqual(out["uni_ct"], out["uni"] - 1e-12)
        self.assertGreaterEqual(out["uni_ct"], 0)

    def test_grid_contains_null_model(self):
        rng = np.random.default_rng(8)
        y = rng.normal(0.005, .045, self.n)
        Z_ = (self.X - self.X.mean(0)) / self.X.std(0)
        m = K4._enet(Z_, y, max(K4.ALPHAS))
        self.assertEqual(int(np.sum(m.coef_ != 0)), 0)


if __name__ == "__main__":
    unittest.main()
