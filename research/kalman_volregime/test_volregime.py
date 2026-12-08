import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "kalman_regime"))
import regime as R  # noqa: E402
import volregime as V  # noqa: E402
import zoo  # noqa: E402
from test_regime import synthetic  # noqa: E402


class VolRegimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = synthetic(end="2013-12-31")
        raw.to_csv("/tmp/vr_a.csv")
        cut = pd.Timestamp("2012-03-01")
        sh = raw.copy()
        sh.loc[cut:, zoo.ETFS + zoo.SECTORS] *= np.exp(np.cumsum(np.random.default_rng(9).normal(0, 0.05, len(sh.loc[cut:]))))[:, None]
        sh.to_csv("/tmp/vr_b.csv")
        cls.cut = cut
        out = []
        for f in ("/tmp/vr_a.csv", "/tmp/vr_b.csv"):
            p, a, c = zoo.load(f)
            p2 = R.hmm_filtered(p, a, 2, 2011, 2013)
            F, r = V.forecasts(p, p2)
            out.append((p, F, r))
        cls.A, cls.B = out

    def test_forecasts_causal(self):
        for k in self.A[1]:
            x = self.A[1][k].loc[: self.cut - pd.Timedelta(days=1)]
            y = self.B[1][k].loc[: self.cut - pd.Timedelta(days=1)]
            self.assertTrue(np.allclose(x.to_numpy(), y.to_numpy(), equal_nan=True), k)

    def test_trend_book_causal_and_capped(self):
        pa, Fa, ra = self.A
        pb, Fb, rb = self.B
        for k in ("RV63", "HMM"):
            wa = V.trend_book(pa, ra, Fa[k].reindex(pa.index))
            wb = V.trend_book(pb, rb, Fb[k].reindex(pb.index))
            m = wa.index < self.cut
            self.assertTrue(np.allclose(wa[m].to_numpy(), wb[m].to_numpy()), k)
            self.assertTrue((wa.sum(axis=1) <= 1 + 1e-9).all())

    def test_hmm_forecast_positive(self):
        h = self.A[1]["HMM"].dropna()
        self.assertTrue(len(h) > 0 and (h > 0).all().all())


if __name__ == "__main__":
    unittest.main()
