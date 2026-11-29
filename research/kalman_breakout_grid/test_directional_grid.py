import unittest
from baseline import Tick,Config,simulate
from directional_grid import direction,evaluate,aggregate
from grid_spacing import evaluate as spacing_evaluate

class DirectionalGridTests(unittest.TestCase):
    def cfg(self):
        return Config(2,2,1,.25,.1,100,100,300,120,.25,4,120000)
    def test_direction_frozen(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,102.9,103.1),Tick(2,96.9,97.1)]
        trace=[]
        calls=[]
        def side(t):
            calls.append(t.ts)
            return 1 if t.ts==0 else -1
        simulate(ticks,self.cfg(),trace=trace.append,direction_at=side)
        self.assertEqual(calls,[0])
        self.assertEqual([l["side"] for l in trace[0]["legs"]],[1])
    def test_short_only(self):
        trace=[]
        simulate([Tick(0,99.9,100.1),Tick(1,96.9,97.1),Tick(2,102.9,103.1)],self.cfg(),trace=trace.append,direction_at=lambda t:-1)
        self.assertEqual([l["side"] for l in trace[0]["legs"]],[-1])
    def test_zero_and_invalid(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,102.9,103.1)]
        self.assertEqual(simulate(ticks,self.cfg(),direction_at=lambda t:0)["placements"],0)
        with self.assertRaises(ValueError):
            simulate(ticks,self.cfg(),direction_at=lambda t:True)
    def test_gate(self):
        f=dict(kalman_slope_bps=1,er20=.1,chop14=60,rv_ratio20_60=None)
        self.assertEqual(direction("kalman_sign",f),1)
        self.assertEqual(direction("kalman_regime",f),0)
        f.update(er20=.8,chop14=30,kalman_slope_bps=-1)
        self.assertEqual(direction("kalman_regime",f),-1)
        self.assertEqual(direction("kalman_sign",None),0)
    def test_control_equivalence(self):
        ticks=[Tick(i*5,100+.003*i-.001,100+.003*i+.001) for i in range(720)]
        v=evaluate(ticks)
        self.assertEqual(len(v),16)
        ctrl=spacing_evaluate(ticks)["scenarios"]
        for row in v:
            if row["model"]=="both":
                a=next(x for x in ctrl if (x["model"],x["fee"],x["slip"])==(row["spacing"],row["fee"],row["slip"]))
                for k in ("pnl","fills","placements"):
                    self.assertEqual(row[k],a[k])
    def test_flat_not_win(self):
        ticks=[Tick(i*5,99.999,100.001) for i in range(720)]
        for v in aggregate([dict(scenarios=evaluate(ticks))]):
            self.assertEqual(v["positive_hours"],0)
            self.assertIsNone(v["pnl_per_fill"])
if __name__=="__main__":
    unittest.main()
