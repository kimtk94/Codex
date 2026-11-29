import unittest
from baseline import Tick
from regime_outcomes import link,summarize,EXTRA_COSTS
from event_study import HORIZONS

def dense():
    return [Tick(i*5,100+i*.001-.001,100+i*.001+.001) for i in range(720)]

class RegimeOutcomeTests(unittest.TestCase):
    def test_event_horizons_and_accounting(self):
        result=link(dense())
        self.assertGreater(result["events"],0)
        self.assertEqual(len(result["rows"]),result["events"]*len(HORIZONS))
        for r in result["rows"]:
            if r["status"]=="OBSERVED":
                self.assertLessEqual(r["mae_bps"],r["quote_return_bps"])
                self.assertGreaterEqual(r["mfe_bps"],r["quote_return_bps"])
                for c,n in zip(EXTRA_COSTS,r["net"]):
                    self.assertAlmostEqual(n["return_bps"],r["quote_return_bps"]-c)
    def test_missing_regime_not_range(self):
        rows=link(dense())["rows"]
        self.assertTrue(any(r["trend"]=="HOLD_WARMUP" for r in rows))
        self.assertTrue(any(r["trend"]=="TREND_UP" for r in rows))
    def test_future_invariance(self):
        t=dense()
        a=link(t)["rows"]
        b=link([x if x.ts<1800 else Tick(x.ts,x.bid*1.01,x.ask*1.01) for x in t])["rows"]
        f=lambda rows:[(r["signal_utc"],r["horizon_seconds"],r["features"],r["trend"]) for r in rows if r["signal_utc"]<1800]
        self.assertEqual(f(a),f(b))
    def test_hold_not_loss(self):
        rows=[dict(trend="RANGE",horizon_seconds=60,status="HOLD")]
        for v in summarize(rows,("trend","horizon_seconds")):
            self.assertEqual((v["signals"],v["observed"],v["hold"],v["wins"],v["losses"]),(1,0,1,0,0))
            self.assertIsNone(v["mean_net_bps"])
    def test_cost_monotonic_and_counts(self):
        rows=link(dense())["rows"]
        for v in summarize(rows,("trend","horizon_seconds")):
            self.assertEqual(v["observed"],v["wins"]+v["losses"]+v["flat"])
            self.assertEqual(v["signals"],v["observed"]+v["hold"])
        for r in rows:
            if r["status"]=="OBSERVED":
                self.assertGreater(r["net"][0]["return_bps"],r["net"][1]["return_bps"])
    def test_empty_summary(self):
        self.assertEqual(summarize([],("trend",)),[])

if __name__=="__main__":
    unittest.main()
