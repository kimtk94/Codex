import unittest
from baseline import Tick
from trigger_diagnostics import observe

class TriggerTests(unittest.TestCase):
    def make(self,quotes,side=1,reason="timeout",legs=()):
        t=[Tick(*q) for q in quotes]
        b=dict(placement=dict(mid=100.,step=2.,spread=1.),start=t[0].ts,end=t[-1].ts,
               reason=reason,legs=legs,pnl=0.)
        return observe(t,0,len(t)-1,b,side)
    def test_opposite_only(self):
        r=self.make([(0,99.5,100.5),(1,97.,98.),(300,99.,100.)])
        self.assertEqual(r["status"],"OPPOSITE_TOUCH_ONLY")
        self.assertEqual(r["down_touch_seconds"],1)
    def test_expiry_excludes_quote(self):
        r=self.make([(0,99.5,100.5),(1,99.,101.),(300,101.,103.)])
        self.assertEqual(r["status"],"NEITHER_TOUCH")
        self.assertIsNone(r["up_touch_seconds"])
        self.assertEqual(r["up_remaining_steps"],.5)
    def test_duplicate_timestamp(self):
        r=self.make([(0,99.5,100.5),(0,101.,102.),(1,100.,101.)],legs=[{}],reason="stop")
        self.assertEqual(r["up_touch_seconds"],0)
        self.assertEqual(r["status"],"FILLED")
    def test_censored(self):
        r=self.make([(0,99.5,100.5),(1,97.,98.)],reason="end_of_sample")
        self.assertEqual(r["status"],"CENSORED_NO_FILL")
    def test_both(self):
        r=self.make([(0,99.5,100.5),(1,97.,98.)],side=0,reason="stop",legs=[{}])
        self.assertEqual(r["status"],"FILLED")
    def test_mismatch(self):
        with self.assertRaisesRegex(ValueError,"touch/fill"):
            self.make([(0,99.5,100.5),(1,101.,103.)],reason="stop")
    def test_placement_only(self):
        r=self.make([(0,99.5,100.5)],reason="end_of_sample")
        self.assertEqual(r["observations"],0)
        self.assertIsNone(r["up_remaining_steps"])
