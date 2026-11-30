import unittest
from baseline import Tick
from matched_horizons import observe

class HorizonTests(unittest.TestCase):
    def run_case(self, changes=(), end=1800, side=1):
        times=sorted(set(range(0,end+1,60))|{t for t,_,_ in changes})
        quotes={t:(b,a) for t,b,a in changes}
        ticks=[Tick(t,*quotes.get(t,(99.5,100.5))) for t in times]
        return observe(ticks,times,0,2.,side)
    def test_timeout_exclusion(self):
        r=self.run_case([(300,101.,103.)])
        self.assertEqual([x["outcome"] for x in r["rows"]],["NEITHER","UP","UP","UP"])
    def test_opposite(self):
        r=self.run_case([(240,97.,98.)])
        self.assertEqual(r["rows"][0]["directional"],"OPPOSITE_ONLY")
    def test_both(self):
        r=self.run_case([(120,101.,103.),(480,97.,98.)])
        self.assertEqual([x["directional"] for x in r["rows"]],["SELECTED_ONLY","BOTH","BOTH","BOTH"])
    def test_common_censoring(self):
        r=self.run_case(end=900)
        self.assertEqual(r,{"status":"HOLD_COVERAGE","rows":[]})
    def test_gap(self):
        ticks=[Tick(t,99.5,100.5) for t in (0,60,300,1800)]
        self.assertEqual(observe(ticks,[t.ts for t in ticks],0,2.,1)["status"],"HOLD_COVERAGE")
    def test_abstain(self):
        r=self.run_case([(120,101.,103.)],side=0)
        self.assertEqual(r["rows"][0]["directional"],"ABSTAIN")
        self.assertEqual(r["rows"][0]["outcome"],"UP")
