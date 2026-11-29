import unittest
from baseline import Tick,Config,simulate
from basket_attribution import check_basket
from oco_pilot import evaluate

class OCOPilotTests(unittest.TestCase):
    def cfg(self):
        return Config(2,2,1,.25,.1,100,100,300,120,.25,4,120000)
    def test_reversal_cancels_opposite(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,102.9,103.1),Tick(2,96.9,97.1)]
        a,b=[],[]
        simulate(ticks,self.cfg(),trace=a.append)
        simulate(ticks,self.cfg(),trace=b.append,oco=True)
        self.assertEqual(check_basket(a[0])["side_type"],"BOTH")
        self.assertEqual(check_basket(b[0])["side_type"],"LONG")
    def test_same_side_levels_retained(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,102.9,103.1),Tick(2,104.9,105.1)]
        self.assertEqual(simulate(ticks,self.cfg()),simulate(ticks,self.cfg(),oco=True))
        self.assertEqual(simulate(ticks,self.cfg(),oco=True)["fills"],2)
    def test_simultaneous_hold(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,97.9,102.1)]
        with self.assertRaisesRegex(ValueError,"simultaneous"):
            simulate(ticks,self.cfg(),oco=True)
    def test_timeout_precedes_trigger(self):
        ticks=[Tick(0,99.9,100.1),Tick(100,99.9,100.1),Tick(200,99.9,100.1),Tick(300,97.9,102.1)]
        self.assertEqual(simulate(ticks,self.cfg(),oco=True)["fills"],0)
    def test_no_fill_equal(self):
        ticks=[Tick(0,99.9,100.1),Tick(1,99.9,100.1)]
        self.assertEqual(simulate(ticks,self.cfg()),simulate(ticks,self.cfg(),oco=True))
    def test_paired_coverage(self):
        ticks=[Tick(i*5,100+.003*i-.001,100+.003*i+.001) for i in range(720)]
        rows=evaluate(ticks)
        self.assertEqual(len(rows),4)
        self.assertTrue(all(r["paired"] and r["delta"]==0 for r in rows))
if __name__=="__main__":
    unittest.main()
