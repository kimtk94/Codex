import unittest
from baseline import Config,Tick,simulate
from dynamic_capacity_pilot import capacity
class DynamicCapacityTests(unittest.TestCase):
    def cfg(self):
        return Config(2.,11,1.,.25,.1,10.,10.,300.,120.,.25,11,120000.)
    def ticks(self):
        return [Tick(0,100,100.1),Tick(1,108,108.1),Tick(2,108,108.1)]
    def test_strict_budget(self):
        self.assertEqual(capacity(9.3,self.cfg(),1),0)
        self.assertEqual(capacity(1.3,self.cfg(),1),4)
        self.assertEqual(capacity(1.3,self.cfg(),.5),2)
    def test_zero_reject(self):
        r=simulate(self.ticks(),self.cfg(),capacity_at=lambda t:0)
        self.assertEqual((r["fills"],r["placements"],r["capacity_skips"]),(0,0,3))
    def test_frozen_cap(self):
        trace=[]
        r=simulate(self.ticks(),self.cfg(),capacity_at=lambda t:1 if t.ts==0 else 11,trace=trace.append)
        self.assertEqual(len(trace[0]["legs"]),1)
        self.assertEqual(r["placed_capacities"][0],1)
    def test_full_parity(self):
        a=simulate(self.ticks(),self.cfg())
        b=simulate(self.ticks(),self.cfg(),capacity_at=lambda t:11)
        self.assertEqual(a,{k:v for k,v in b.items() if k not in ("capacity_skips","placed_capacities")})
    def test_invalid(self):
        for value in (-1,12,True,1.5):
            with self.assertRaises(ValueError):
                simulate(self.ticks(),self.cfg(),capacity_at=lambda t:value)
