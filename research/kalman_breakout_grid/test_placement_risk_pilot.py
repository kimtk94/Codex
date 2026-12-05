import unittest
from baseline import Config
from placement_risk_pilot import allowed
class PlacementRiskTests(unittest.TestCase):
    def cfg(self):
        return Config(2.,11,1.,.25,.1,10.,10.,300.,120.,.25,11,120000.)
    def test_control(self):
        self.assertTrue(allowed(100,self.cfg(),"control"))
    def test_single_leg(self):
        self.assertTrue(allowed(9,self.cfg(),"single_leg"))
        self.assertFalse(allowed(10,self.cfg(),"single_leg"))
    def test_capacity(self):
        self.assertTrue(allowed(.1,self.cfg(),"full_capacity"))
        self.assertFalse(allowed(.3,self.cfg(),"full_capacity"))
    def test_invalid(self):
        for spread,policy in ((-1,"control"),(float("nan"),"single_leg"),(1,"unknown")):
            with self.assertRaises(ValueError):
                allowed(spread,self.cfg(),policy)
