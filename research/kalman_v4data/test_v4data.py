import unittest

import numpy as np
import pandas as pd

import indicators as I
import v4data as V


def ref_rsi(x, n=14):
    """Plain textbook Wilder RSI, independent loop."""
    ch = [x[i] - x[i - 1] for i in range(1, len(x))]
    g = [max(c, 0) for c in ch]
    l = [max(-c, 0) for c in ch]
    ag, al = sum(g[:n]) / n, sum(l[:n]) / n
    out = [None] * n + [100 - 100 / (1 + ag / al)]
    for i in range(n, len(ch)):
        ag = (ag * (n - 1) + g[i]) / n
        al = (al * (n - 1) + l[i]) / n
        out.append(100 - 100 / (1 + ag / al))
    return out


class Indicators(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(0)
        self.p = pd.Series(100 * np.exp(np.cumsum(rng.normal(0, .01, 300))),
                           index=pd.bdate_range("2020-01-01", periods=300))

    def test_rsi_matches_reference(self):
        r = I.rsi(self.p)
        ref = ref_rsi(list(self.p.values))
        for a, b in zip(r.values[14:], ref[14:]):
            self.assertAlmostEqual(a, b, places=9)
        self.assertTrue(r.iloc[:14].isna().all())
        self.assertTrue(((r.dropna() >= 0) & (r.dropna() <= 100)).all())

    def test_macd_reference_and_causal(self):
        m = I.macd(self.p)
        e = lambda s, n: s.ewm(alpha=2 / (n + 1), adjust=False).mean()  # noqa: E731
        mm = e(self.p, 12) - e(self.p, 26)
        self.assertTrue(np.allclose(m["macd"].iloc[30:], mm.iloc[30:]))
        cut = I.macd(self.p.iloc[:200])
        self.assertTrue(np.allclose(cut.iloc[30:200], m.iloc[30:200]))
        rc = I.rsi(self.p.iloc[:200])
        self.assertTrue(np.allclose(rc.iloc[14:200], I.rsi(self.p).iloc[14:200]))


class Vintages(unittest.TestCase):
    def frame(self):
        # obs 2019-12 seen only from ALFRED start (assumed lag); obs 2020-01-10 released 01-15, revised 02-01
        rows = [("2019-12-06", "2020-01-02", "2020-01-31", 1.0),
                ("2019-12-06", "2020-02-01", "9999-12-31", 1.1),
                ("2020-01-10", "2020-01-15", "2020-01-31", 2.0),
                ("2020-01-10", "2020-02-01", "9999-12-31", 2.5),
                ("2020-01-17", "2020-01-22", "9999-12-31", 3.0)]
        df = pd.DataFrame(rows, columns=["date", "realtime_start", "realtime_end", "value"])
        for c in ["date", "realtime_start"]:
            df[c] = pd.to_datetime(df[c])
        df["realtime_end"] = pd.to_datetime(df["realtime_end"].replace("9999-12-31", "2262-04-11"))
        return df

    def test_first_release_and_backfill_flag(self):
        fr = V.first_release(self.frame(), lag_days=5)
        self.assertTrue(fr.loc["2019-12-06", "assumed_lag"])
        self.assertEqual(fr.loc["2019-12-06", "first_public"], pd.Timestamp("2019-12-11"))
        self.assertEqual(fr.loc["2020-01-10", "first_value"], 2.0)
        self.assertEqual(fr.loc["2020-01-10", "latest_value"], 2.5)

    def test_as_of_never_sees_future(self):
        s = V.as_of(self.frame(), 5, pd.DatetimeIndex(["2019-12-10", "2019-12-31", "2020-01-16",
                                                         "2020-01-25", "2020-02-05"]))
        self.assertTrue(np.isnan(s.iloc[0]))       # not yet public
        self.assertEqual(s.iloc[1], 1.0)           # backfilled first value
        self.assertEqual(s.iloc[2], 2.0)           # first release, not the later revision
        self.assertEqual(s.iloc[3], 3.0)
        self.assertEqual(s.iloc[4], 3.0)

    def test_early_vintage_is_floored(self):
        df = self.frame()
        df.loc[4, "realtime_start"] = pd.Timestamp("2020-01-10")   # vintage dated before the observation
        fr = V.first_release(df, lag_days=5)
        self.assertEqual(fr.loc["2020-01-17", "first_public"], pd.Timestamp("2020-01-22"))
        s = V.as_of(df, 5, pd.DatetimeIndex(["2020-01-20"]))
        self.assertEqual(s.iloc[0], 2.0)

    def test_audit_flags(self):
        idx = pd.bdate_range("2020-01-01", periods=100)
        s = pd.Series(1 + np.random.default_rng(1).normal(0, .01, 100).cumsum(), index=idx)
        s.iloc[50] = 50
        a = V.series_audit(s, "D", idx[-1])
        self.assertEqual(a["duplicates"], 0)
        self.assertGreaterEqual(a["jump_z_over_8"], 1)
        self.assertFalse(a["stale"])


if __name__ == "__main__":
    unittest.main()
