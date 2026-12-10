import unittest

import numpy as np
import pandas as pd

from pipeline import HOLD, build_panel, fit_predict, report


def synthetic(n=2600, m=9, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2005-01-03", periods=n)
    px = pd.DataFrame(100 * np.exp(np.cumsum(0.0003 + 0.01 * rng.standard_normal((n, m)), axis=0)),
                      index=idx, columns=[f"S{i}" for i in range(m)])
    return px, px.notna() & (px.notna().cumsum() >= 252)


class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.px, cls.el = synthetic()
        cls.panel = build_panel(cls.px, cls.el)

    def test_label_is_future_window_after_trade(self):
        row = self.panel.dropna(subset=["fwd"]).iloc[50]
        p = self.px.index.get_loc(row["date"])
        lp = np.log(self.px[row["symbol"]])
        self.assertAlmostEqual(row["fwd"], lp.iloc[p + 1 + HOLD] - lp.iloc[p + 1])
        self.assertEqual(row["label_end"], self.px.index[p + 1 + HOLD])

    def test_features_ignore_future_prices(self):
        shocked = self.px.copy()
        cut = self.px.index[1500]
        shocked.loc[cut:] *= 7.0
        p2 = build_panel(shocked, self.el)
        a = self.panel[self.panel["date"] < cut].filter(like="rk_").to_numpy()
        b = p2[p2["date"] < cut].filter(like="rk_").to_numpy()
        self.assertTrue(np.allclose(a, b, equal_nan=True))

    def test_training_labels_end_before_test_year(self):
        pred = fit_predict(self.panel, [2010, 2011], "2005-01-01")
        for y, g in pred.groupby(pred["date"].dt.year):
            self.assertLess(g["train_last_label_end"].iloc[0], pd.Timestamp(f"{y}-01-01"))

    def test_report_runs_and_noise_does_not_pass(self):
        pred = fit_predict(self.panel, range(2010, 2015), "2005-01-01")
        rep = report(pred, 3)
        self.assertIn("PASS", rep["criteria"])
        self.assertLess(abs(rep["primary"]["10bp"]["mean_ic"]), 0.1)


if __name__ == "__main__":
    unittest.main()
