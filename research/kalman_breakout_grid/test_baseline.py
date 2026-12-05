import unittest
from dataclasses import replace
from baseline import Config, Tick, simulate

C = Config(step=1,levels=2,units=1,fee_per_unit_side=.1,
           slippage=.1,take=100,stop=100,max_seconds=60,max_gap=60,
           max_spread_ratio=.3,max_positions=4,capital=1000)

class GridTests(unittest.TestCase):
    def test_gap_fill_is_not_stop_price(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,102,102.2)],C)
        self.assertEqual(r["fills"],2)
        self.assertAlmostEqual(r["net_pnl"],-1.2)
        self.assertEqual(r["baskets"][0]["reason"],"end_of_sample")

    def test_both_directions_can_lose(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,101,101.2),
                    Tick(2,98.8,99),Tick(3,99.9,100.1)],C)
        self.assertEqual(r["fills"],2)
        self.assertLess(r["net_pnl"],0)

    def test_spread_gate(self):
        r=simulate([Tick(0,99,101),Tick(1,99,101)],C)
        self.assertEqual(r["fills"],0)
        self.assertEqual(r["skipped_ticks"],2)

    def test_missing_quotes_fail_closed(self):
        with self.assertRaisesRegex(ValueError,"quote gap"):
            simulate([Tick(0,99.9,100.1),Tick(61,99.9,100.1)],C)

    def test_invalid_quotes(self):
        for ticks in ([Tick(0,101,100),Tick(1,100,101)],
                      [Tick(1,99.9,100.1),Tick(0,99.9,100.1)],
                      [Tick(0,float("nan"),101),Tick(1,100,101)]):
            with self.assertRaises(ValueError):
                simulate(ticks,C)

    def test_exposure_cap(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,103,103.2)],
                   replace(C,max_positions=1))
        self.assertEqual(r["max_open"],1)
        self.assertEqual(r["fills"],1)

    def test_basket_stop_and_no_same_tick_reentry(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,101,101.2)],
                   replace(C,stop=.1))
        self.assertEqual(r["baskets"][0]["reason"],"stop")
        self.assertEqual(r["fills"],1)

    def test_profit_after_costs(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,101,101.2),
                    Tick(2,103,103.2)],replace(C,take=1,max_positions=1))
        self.assertEqual(r["baskets"][0]["reason"],"take")
        self.assertAlmostEqual(r["net_pnl"],1.4)

    def test_no_fill_on_placement_tick(self):
        r=simulate([Tick(0,99.9,100.1),Tick(1,99.9,100.1)],C)
        self.assertEqual(r["fills"],0)

if __name__=="__main__":
    unittest.main()
