import unittest
from timeout_grid import trace_stats, evaluate, aggregate

class TimeoutGridTests(unittest.TestCase):
    def b(self,reason,end,pnl=0.,filled=False):
        return dict(reason=reason,start=0.,end=end,pnl=pnl,legs=[{}] if filled else [],
                    mfe=2. if filled else None,mae=-3. if filled else None)
    def test_short_sample(self):
        v=trace_stats([self.b("end_of_sample",100,-1.,True),self.b("timeout",300)],5)
        self.assertEqual(v["short_end_sample_filled"],1)
        self.assertEqual(v["short_end_sample_pnl"],-1.)
        self.assertEqual(v["mfe"],[2.])
        self.assertEqual(v["filled_close_reasons"],{"end_of_sample":1})
    def test_not_short(self):
        v=trace_stats([self.b("end_of_sample",300)],5)
        self.assertEqual(v["end_sample_baskets"],1)
        self.assertEqual(v["short_end_sample_baskets"],0)
    def test_empty(self):
        self.assertEqual(trace_stats([],30)["mae"],[])
        self.assertTrue(all(x["median_mfe"] is None for x in aggregate([])))
    def test_invalid_horizon(self):
        for h in (0,7,5.,True):
            with self.assertRaisesRegex(ValueError,"invalid horizon"): evaluate([],h)
