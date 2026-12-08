import unittest

import pandas as pd

import universe as u

CSV = b'date,tickers\n2005-01-03,"AAA,BBB,CCC"\n2006-06-01,"AAA,CCC,DDD"\n2008-01-02,"AAA,BBB,DDD"\n'


class UniverseTests(unittest.TestCase):
    def setUp(self):
        self.m = u.load_membership(CSV)

    def test_point_in_time_lookup(self):
        d = pd.DatetimeIndex(["2005-12-30", "2006-06-01", "2007-12-31", "2008-01-02"])
        got = u.members_on(self.m, d)
        self.assertEqual(got[d[0]], {"AAA", "BBB", "CCC"})
        self.assertEqual(got[d[1]], {"AAA", "CCC", "DDD"})  # change effective that day
        self.assertEqual(got[d[2]], {"AAA", "CCC", "DDD"})  # never uses later rows
        self.assertEqual(got[d[3]], {"AAA", "BBB", "DDD"})

    def test_before_first_row_is_empty(self):
        got = u.members_on(self.m, pd.DatetimeIndex(["2004-12-31"]))
        self.assertEqual(list(got.values())[0], frozenset())

    def test_reentry_detected(self):
        self.assertEqual(u.reuse_suspects(self.m), ["BBB"])

    def test_yahoo_symbol(self):
        self.assertEqual(u.yahoo_symbol("BRK.B"), "BRK-B")


if __name__ == "__main__":
    unittest.main()
