import unittest
from baseline import Tick
from breakout_entry_policy import decisions,evaluate_event

class EntryPolicyTests(unittest.TestCase):
    def test_confirm_then_execute(self):
        t=[Tick(i,p,p) for i,p in enumerate([101,99,98,101,102,103])]
        self.assertEqual(decisions(t,0,5,1,100,300),{"immediate":(0,1),"reversal":(2,-1),"retest":(4,1)})
    def test_duplicate_time_wait(self):
        t=[Tick(i,p,p) for i,p in [(0,101),(1,99),(1,98),(2,98),(3,101),(4,102),(5,103)]]
        self.assertEqual(decisions(t,0,6,1,100,300)["reversal"],(3,-1))
    def test_no_trigger(self):
        t=[Tick(i,101,101) for i in range(6)]
        self.assertEqual(decisions(t,0,5,1,100,300),{"immediate":(0,1)})
    def test_gap_hold(self):
        t=[Tick(i,101,101) for i in (0,900)]
        r=evaluate_event(t,[0,900],dict(signal_utc=0,side=1,boundary=100))
        self.assertTrue(all(x["status"]=="HOLD" for x in r))
