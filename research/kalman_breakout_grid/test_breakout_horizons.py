import unittest
from baseline import Tick
from event_study import study
from breakout_horizons import evaluate,summarize,HORIZONS

class HorizonTests(unittest.TestCase):
    def test_default_unchanged(self):
        ticks=[Tick(i,100+i*.001,100+i*.001+.001) for i in range(3600)]
        self.assertEqual(study(ticks),study(ticks,horizons=(30,60,300)))
    def test_embargo_and_censor(self):
        ticks=[Tick(i,100+i*.001,100+i*.001+.001) for i in range(3600)]
        rows=evaluate(ticks,"XAUUSD","2024-01-10T01")
        events=sorted({r["signal"] for r in rows})
        self.assertTrue(events)
        self.assertTrue(all(b-a>=900 for a,b in zip(events,events[1:])))
        self.assertEqual(len(rows),len(events)*len(HORIZONS))
        self.assertTrue(any(r["status"]=="HOLD" for r in rows))
    def test_hold_not_zero_return(self):
        r=summarize([dict(symbol="XAUUSD",hour="2024-01-10T01",regime="TREND_UP",horizon=900,status="HOLD")])
        self.assertTrue(all(x["mean_net"] is None and x["observed"]==0 and x["hold"]==1 for x in r))
    def test_invalid_horizons(self):
        with self.assertRaises(ValueError):
            study([],horizons=(60,60))
