import unittest
from baseline import Tick
from grid_spacing import spacing,evaluate,aggregate,MODELS
from oco_pilot import evaluate as oco_evaluate

class GridSpacingTests(unittest.TestCase):
    def test_legacy_formula(self):
        self.assertAlmostEqual(spacing("legacy",1,.2),2.8)
        self.assertAlmostEqual(spacing("legacy",2,3),12)
    def test_wider_candidates(self):
        for atr,spread in ((0,0),(1,2),(20,.1),(2,3)):
            for model in MODELS:
                self.assertGreaterEqual(spacing(model,atr,spread),spacing("legacy",atr,spread))
        self.assertAlmostEqual(spacing("total4",1,2),10.8)
    def test_invalid(self):
        for model,atr,spread in (("unknown",1,1),("legacy",-1,1),("legacy",1,float("nan"))):
            with self.assertRaises(ValueError):
                spacing(model,atr,spread)
    def test_matched_legacy(self):
        ticks=[Tick(i*5,100+.003*i-.001,100+.003*i+.001) for i in range(720)]
        v=evaluate(ticks)
        self.assertEqual(len(v["scenarios"]),10)
        self.assertEqual(v["diagnostic"]["eligible_minutes"],39)
        for control in oco_evaluate(ticks):
            if control["threshold"]!=0:
                continue
            a=next(x for x in v["scenarios"] if x["model"]=="legacy" and x["fee"]==control["fee"] and x["slip"]==control["slip"])
            b=control["models"][0]
            for key in ("pnl","fills","placements"):
                self.assertEqual(a[key],b[key])
    def test_no_fill_not_win(self):
        ticks=[Tick(i*5,99.999,100.001) for i in range(720)]
        v=evaluate(ticks)
        for x in aggregate([v]):
            self.assertEqual(x["fills"],0)
            self.assertEqual(x["positive_traded_hours"],0)
            self.assertIsNone(x["pnl_per_fill"])
    def test_missing_coverage(self):
        with self.assertRaises(ValueError):
            evaluate([Tick(0,100,101)])

if __name__=="__main__":
    unittest.main()
