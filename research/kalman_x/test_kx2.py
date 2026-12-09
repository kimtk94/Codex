import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kx2 as K2  # noqa: E402
from test_kx import synth  # noqa: E402


class OU(unittest.TestCase):
    def test_recovers_beta_and_ar(self):
        rng = np.random.default_rng(4)
        n = 3000
        rm = rng.normal(0, .01, n)
        X = np.zeros(n)
        for k in range(1, n):
            X[k] = 0.8 * X[k - 1] + rng.normal(0, .005)
        rs = 1.3 * rm + np.diff(np.r_[0, X])
        beta, s, b = K2.ou_signal(rs, rm)
        self.assertAlmostEqual(beta, 1.3, delta=0.05)
        self.assertAlmostEqual(b, 0.8, delta=0.05)
        self.assertIsNotNone(s)

    def test_hysteresis(self):
        seq = [0.0, -1.3, -1.0, -0.6, -0.4, 1.3, 0.6, 0.4, None]
        pos, path = 0, []
        for s in seq:
            pos = K2.step_state(pos, s)
            path.append(pos)
        self.assertEqual(path, [0, 1, 1, 1, 0, -1, -1, 0, 0])


class Causal(unittest.TestCase):
    def test_kx05_ignores_future(self):
        prices, _ = synth(600)
        cut = prices.index[400]
        w1, _ = K2.kx05_weights(prices)
        p2 = prices.copy()
        p2.loc[prices.index > cut] *= np.exp(np.random.default_rng(9).normal(0, .2, p2.loc[prices.index > cut].shape))
        w2, _ = K2.kx05_weights(p2)
        pd.testing.assert_frame_equal(w1.loc[:cut], w2.loc[:cut])

    def test_kx05_hedge_offsets_sector_beta(self):
        prices, _ = synth(600)
        w, _ = K2.kx05_weights(prices)
        self.assertTrue((w[K2.SECT9].abs().max(axis=1) <= 1 / 9 + 1e-12).all())
        self.assertTrue((w.drop(columns=K2.SECT9 + ["SPY"]) == 0).all().all())


class DFM(unittest.TestCase):
    def test_dfm_causal_and_psd(self):
        prices, _ = synth(1300)
        cols = K2.Z.ETFS
        d = prices.index[1100]
        fc1, log1 = K2.dfm_forecasts(prices, [d], cols)
        p2 = prices.copy()
        p2.loc[prices.index > d] *= 1.5
        fc2, _ = K2.dfm_forecasts(p2, [d], cols)
        A, S = fc1[d]
        self.assertIsNotNone(S, log1)
        np.testing.assert_allclose(S, fc2[d][1])
        self.assertGreater(np.linalg.eigvalsh(S).min(), 0)

    def test_fit_failure_falls_back_and_counts(self):
        prices, _ = synth(1300)

        def boom(_):
            raise RuntimeError("synthetic failure")
        d = prices.index[1100]
        fc, log = K2.dfm_forecasts(prices, [d], K2.Z.ETFS, fit=boom)
        self.assertIsNone(fc[d][1])
        self.assertTrue(log[0]["status"].startswith("fail"))


class Blend(unittest.TestCase):
    def test_sleeve_blend_constant_returns(self):
        idx = pd.bdate_range("2020-01-01", periods=60)
        a = pd.Series(0.001, index=idx); b = pd.Series(0.0, index=idx)
        r = K2.sleeve_blend(a, b, 0.8)["ret"]
        self.assertAlmostEqual(r.iloc[0], 0.0008)
        self.assertTrue((r > 0).all() and (r < 0.001).all())


if __name__ == "__main__":
    unittest.main()
