import unittest
from baseline import Tick,Config,simulate
from adaptive_pilot import prior_atr

class AdaptiveTests(unittest.TestCase):
    def test_atr_prefix_invariant(self):
        ticks=[Tick(t,100+t*.001,100.02+t*.001) for t in range(500)]
        a=prior_atr(ticks)
        b=prior_atr(ticks[:421])
        self.assertEqual(a[7],b[7])
        self.assertNotIn(5,a)

    def test_step_frozen_and_warmup(self):
        c=Config(1,1,1,0,0,100,100,60,60,.5,2,1000)
        ticks=[Tick(0,99.9,100.1),Tick(1,99.9,100.1),Tick(2,101,101.2)]
        r=simulate(ticks,c,step_at=lambda t:None if t.ts==0 else 1 if t.ts==1 else 10)
        self.assertEqual(r["fills"],1)
        self.assertEqual(r["skipped_ticks"],1)

    def test_no_placement_vs_empty_basket(self):
        c=Config(1,1,1,0,0,100,100,60,60,.25,2,1000)
        blocked=simulate([Tick(0,99,101),Tick(1,99,101)],c)
        self.assertEqual(blocked["spread_skips"],2)
        self.assertEqual(blocked["placements"],0)
        empty=simulate([Tick(0,99.9,100.1),Tick(1,99.9,100.1)],c)
        self.assertEqual(empty["placements"],1)
        self.assertEqual(empty["empty_closes"],1)
        self.assertEqual(empty["fills"],0)

    def test_expiry_cancels_pending_before_fill(self):
        c=Config(1,2,1,0,0,100,100,10,60,.5,4,1000)
        for expiry in (10,11):
            with self.subTest(expiry=expiry):
                r=simulate([Tick(0,99.9,100.1),
                            Tick(expiry,102.9,103.1)],c)
                self.assertEqual(r["fills"],0)
                self.assertEqual(r["empty_closes"],1)
                self.assertEqual(r["net_pnl"],0)

    def test_expiry_liquidates_only_existing_positions(self):
        c=Config(1,2,1,0,0,100,100,10,60,.5,4,1000)
        r=simulate([Tick(0,99.9,100.1),Tick(1,101,101.2),
                    Tick(11,102.9,103.1)],c)
        self.assertEqual(r["fills"],1)
        self.assertEqual(r["baskets"][0]["reason"],"timeout")
        self.assertAlmostEqual(r["net_pnl"],1.7)
