import unittest

import numpy as np
import pandas as pd

import walkforward as wf
from data import EXTENDED


def synthetic(n=2100, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2004-01-01", periods=n)
    data = {s: 100 * np.exp(np.cumsum(0.0003 + 0.01 * rng.standard_normal(n))) for s in EXTENDED}
    df = pd.DataFrame(data, index=idx)
    df.loc[: "2009-12-01", "HYG"] = np.nan  # late listing
    cash = pd.Series(0.0001, index=idx)
    return df, cash


class WalkForwardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prices, cls.cash = synthetic()
        cls.dec, cls.log = wf.walk_forward(cls.prices, cls.cash, 10.0, last_year=2011)

    def test_selection_uses_only_prior_year_data(self):
        for row in self.log:
            self.assertLess(pd.Timestamp(row["data_through"]), pd.Timestamp(f"{row['year']}-01-01"))

    def test_future_shock_cannot_change_earlier_decisions(self):
        shocked = self.prices.copy()
        cut = pd.Timestamp("2011-06-01")
        shocked.loc[cut:] *= np.linspace(1, 5, len(shocked.loc[cut:]))[:, None]
        dec2, log2 = wf.walk_forward(shocked, self.cash, 10.0, last_year=2011)
        before = self.dec.index < cut
        self.assertTrue(np.allclose(self.dec[before].to_numpy(), dec2[before].to_numpy()))
        self.assertEqual(self.log, log2)  # 2010/2011 selections use data before cut

    def test_late_listed_asset_not_held_before_history(self):
        early = self.dec.loc[:"2010-10-31"]
        if len(early):
            self.assertTrue((early["HYG"] == 0).all())

    def test_long_only_capped(self):
        self.assertTrue((self.dec >= -1e-12).all().all())
        self.assertTrue((self.dec.sum(axis=1) <= 1 + 1e-9).all())


if __name__ == "__main__":
    unittest.main()
