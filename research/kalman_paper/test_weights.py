import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weights as W  # noqa: E402


def data(n=1200, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2018-01-01", periods=n)
    cols = W.Z.ETFS + W.Z.SECTORS
    r = rng.normal(0.0003, 0.01, (n, len(cols)))
    prices = pd.DataFrame(100 * np.exp(r.cumsum(0)), index=idx, columns=cols)
    aux = pd.DataFrame({"^IRX": 2 + rng.normal(0, .02, n).cumsum() * .1,
                        "^TNX": 3.5 + rng.normal(0, .02, n).cumsum() * .1,
                        "^VIX": 18 * np.exp(rng.normal(0, .03, n).cumsum() * .1)}, index=idx)
    return prices, aux


class Paper(unittest.TestCase):
    def test_weights_valid_and_sum_to_one(self):
        p, a = data()
        rep = W.build(p, a, 12)
        w = rep["decision"]["weights"]
        self.assertAlmostEqual(sum(w.values()), 1.0, places=3)
        self.assertTrue(all(v >= -1e-9 for v in w.values()))
        self.assertEqual(len(rep["history"]), 12)
        self.assertIn("Current decision", W.to_markdown(rep))

    def test_decision_ignores_data_after_month_end(self):
        p, a = data()
        rep = W.build(p, a, 6)
        d = pd.Timestamp(rep["decision"]["date"])
        p2 = p.copy(); p2.loc[p.index > d] *= 1.2
        rep2 = W.build(p2, a, 6)
        self.assertEqual(rep["decision"], rep2["decision"])

    def test_incomplete_month_is_not_a_decision(self):
        p, a = data()
        last = p.index[-1]
        cut = p.loc[:last - pd.offsets.BDay(3)] if (last + pd.offsets.BDay(1)).month != last.month else p
        me = W.complete_month_ends(cut.index)
        self.assertLess(me[-1], cut.index[-1] + pd.Timedelta(days=1))
        if (cut.index[-1] + pd.offsets.BDay(1)).month == cut.index[-1].month:
            self.assertLess(me[-1], cut.index[-1])

    def test_gate_fails_closed(self):
        p, a = data()
        p2 = p.copy(); p2.iloc[-30:, p2.columns.get_loc("GLD")] = np.nan
        with self.assertRaises(W.DataGateError):
            W.build(p2, a, 6)
        with self.assertRaises(W.DataGateError):
            W.build(p, a, 6, today=p.index[-1] + pd.Timedelta(days=30))
        p3 = p.copy(); p3.iloc[-40:, p3.columns.get_loc("SPY")] *= 2
        with self.assertRaises(W.DataGateError):
            W.build(p3, a, 6)


if __name__ == "__main__":
    unittest.main()
