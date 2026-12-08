import unittest
from baseline import Tick
from session_cost import duration_metrics,summarize,matched,UNIVERSE

def tick(t,spread=1):
    return Tick(t,100-spread/2,100+spread/2)

class SessionCostTests(unittest.TestCase):
    def test_duration_not_tick_count(self):
        t=[tick(0,1),tick(1,2),tick(2,2),tick(10,1),tick(20,1),tick(30,1),tick(40,1),tick(50,1),tick(60,1)]
        r=duration_metrics(t,{0:3},{0})[0]
        self.assertEqual(r["seconds"],60)
        self.assertAlmostEqual(r["mean_spread"],69/60)
    def test_no_extrapolation_or_gap_fill(self):
        r=duration_metrics([tick(0),tick(30),tick(35)],{0:3},{0})[0]
        self.assertEqual(r["seconds"],5)
        self.assertEqual(r["status"],"HOLD_COVERAGE")
        self.assertIsNone(r["mean_spread"])
    def test_cross_minute_split(self):
        t=[tick(x) for x in range(0,121,5)]
        a,b=duration_metrics(t,{0:3,1:.1},{0,1})
        self.assertEqual((a["seconds"],b["seconds"]),(60,60))
        self.assertEqual((a["share_ge1"],b["share_ge1"]),(1,0))
    def test_unordered_rejected(self):
        with self.assertRaises(ValueError):
            duration_metrics([tick(2),tick(1)],{0:1},{0})
    def test_matched_only(self):
        def row(m):
            return dict(minute=m,seconds=60,status="OBSERVED",mean_spread=1,share_ge1=1,share_ge2=0)
        h=[dict(symbol=s,hour_utc="h",minutes=[row(1),row(2+i)]) for i,s in enumerate(UNIVERSE)]
        self.assertEqual(matched(h)[0]["matched_minutes"],1)
        self.assertEqual(matched(h[:-1])[0]["status"],"HOLD_MATCHED_COVERAGE")
        self.assertEqual(summarize([])["observed"],0)
        self.assertIsNone(summarize([])["share_ge1"])
    def test_duplicate_rejected(self):
        h=dict(symbol=UNIVERSE[0],hour_utc="h",minutes=[])
        with self.assertRaises(ValueError):
            matched([h,h])

if __name__=="__main__":
    unittest.main()
