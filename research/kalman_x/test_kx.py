import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kx as K  # noqa: E402


def synth(n=1500, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2001-01-01", periods=n)
    cols = K.Z.ETFS + K.Z.SECTORS
    f = rng.normal(0, .01, (n, 2))
    B = rng.normal(.5, .3, (len(cols), 2))
    r = f @ B.T + rng.normal(0, .006, (n, len(cols)))
    prices = pd.DataFrame(100 * np.exp(r.cumsum(0)), index=idx, columns=cols)
    prices.loc[:idx[400], "GLD"] = np.nan          # late listing
    cash = pd.Series(0.0001, index=idx)
    return prices, cash


class Models(unittest.TestCase):
    def test_all_models_psd_and_finite(self):
        rng = np.random.default_rng(1)
        x = rng.normal(0, .01, (252, 25))
        for m in K.MODELS:
            S, _ = K.forecast(x, m)
            self.assertTrue(np.all(np.linalg.eigvalsh(S) > 0), m)
            self.assertTrue(np.isfinite(K.nll(S, x[:20])), m)

    def test_erc_equalises_risk(self):
        S = np.array([[.04, .01, 0, 0], [.01, .09, .02, 0], [0, .02, .01, 0], [0, 0, 0, .0225]])
        w = K.erc(S)
        rc = w * (S @ w)
        self.assertLess(rc.max() / rc.min() - 1, 1e-4)
        self.assertAlmostEqual(w.sum(), 1.0)
        self.assertTrue((w > 0).all())

    def test_erc_positive_with_negative_correlation(self):
        v = np.array([.15, .15, .2, .1]) / np.sqrt(252)
        C = np.array([[1, .9, -.6, .1], [.9, 1, -.5, .1], [-.6, -.5, 1, .2], [.1, .1, .2, 1]])
        S = C * np.outer(v, v)
        w = K.erc(S)
        self.assertTrue((w > 0).all())
        rc = w * (S @ w)
        self.assertLess(rc.max() / rc.min() - 1, 1e-4)

    def test_gmv_sums_to_one(self):
        S = np.diag([.01, .02, .04])
        self.assertAlmostEqual(K.gmv(S).sum(), 1.0)

    def test_sign_alignment(self):
        cur = np.array([-1.0, -2.0, 1.0])
        self.assertGreater(K.align_sign(cur, None, 0, 0)[0], 0)
        prev = np.array([1.0, 2.0, -1.0])
        self.assertTrue(np.allclose(K.align_sign(cur, prev, 1, None), -cur))


class Causality(unittest.TestCase):
    def setUp(self):
        self.p, self.c = synth()

    def test_kx04_unchanged_by_future_prices(self):
        full = K.kx04_weights(self.p, self.c, "fmk")
        cut = self.p.index[1200]
        p2 = self.p.copy()
        p2.loc[cut + pd.Timedelta(days=1):] *= 1.5          # future shock
        shocked = K.kx04_weights(p2, self.c, "fmk")
        dates = [d for d in full.index if d <= cut]
        self.assertGreater(len(dates), 20)
        self.assertTrue(np.allclose(full.loc[dates].to_numpy(), shocked.loc[dates].to_numpy()))

    def test_kx04_gross_and_vol_target(self):
        w = K.kx04_weights(self.p, self.c, "fm12")
        self.assertTrue((w.abs().sum(1) <= 2.0 + 1e-9).all())

    def test_eligibility_respects_listing(self):
        rets = K.log_returns(self.p)
        d = self.p.index[500]
        self.assertNotIn("GLD", K.eligible(self.p, rets, d, ["SPY", "GLD"]))
        d2 = self.p.index[700]
        self.assertIn("GLD", K.eligible(self.p, rets, d2, ["SPY", "GLD"]))


if __name__ == "__main__":
    unittest.main()
