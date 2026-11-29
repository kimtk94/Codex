import unittest
from baseline import Tick,Config,simulate
from basket_attribution import check_basket,evaluate,aggregate

class BasketAttributionTests(unittest.TestCase):
    def cfg(self):
        return Config(2,2,1,.25,.1,100,100,300,120,.25,4,120000)
    def test_both_side_reconciliation(self):
        t=[Tick(0,99.9,100.1),Tick(1,102.9,103.1),Tick(2,96.9,97.1)]
        rows=[]
        r=simulate(t,self.cfg(),trace=rows.append)
        self.assertEqual(r,simulate(t,self.cfg()))
        b=check_basket(rows[0])
        self.assertEqual(b["side_type"],"BOTH")
        self.assertEqual((b["long_fills"],b["short_fills"]),(1,1))
        self.assertAlmostEqual(b["gross_mid"]-b["spread"]-b["slippage"]-b["fee"],b["pnl"])
    def test_no_fill(self):
        rows=[]
        simulate([Tick(0,99.9,100.1),Tick(1,99.9,100.1)],self.cfg(),trace=rows.append)
        b=check_basket(rows[0])
        self.assertEqual(b["status"],"NO_FILL")
        self.assertIsNone(b["mfe"])
        self.assertEqual(aggregate([b],("side_type",))[0]["wins"],0)
    def test_cost_overrun(self):
        rows=[]
        simulate([Tick(0,99.9,100.1),Tick(1,102.9,103.1),Tick(2,103.0,103.2)],self.cfg(),trace=rows.append)
        b=check_basket(rows[0])
        self.assertEqual(b["attribution"],"COST_OVERRUN")
    def test_tamper_rejected(self):
        rows=[]
        simulate([Tick(0,99.9,100.1),Tick(1,102.9,103.1)],self.cfg(),trace=rows.append)
        rows[0]["pnl"]+=1
        with self.assertRaises(ValueError):
            check_basket(rows[0])
    def test_causal_placement_and_accounting(self):
        ticks=[Tick(i*5,100+.003*i-.001,100+.003*i+.001) for i in range(720)]
        vals=evaluate(ticks)
        self.assertEqual(len(vals),4)
        self.assertTrue(any(v["placements"] for v in vals))
        for v in vals:
            self.assertEqual(v["placements"],len(v["baskets"]))
            self.assertTrue(all(b["start"]>=21*60 for b in v["baskets"]))
            self.assertAlmostEqual(v["pnl"],sum(b["pnl"] for b in v["baskets"]))
    def test_missing_coverage(self):
        with self.assertRaises(ValueError):
            evaluate([Tick(0,100,101)])
if __name__=="__main__":
    unittest.main()
