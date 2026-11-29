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
