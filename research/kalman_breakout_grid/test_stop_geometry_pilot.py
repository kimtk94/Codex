import unittest
from baseline import Config
from stop_geometry_pilot import diagnose

class StopGeometryTests(unittest.TestCase):
    def fixture(self,gross=0.,spread=12.,end=1.,reason="stop"):
        net=gross-spread-.2-.5
        return dict(start=0.,end=end,reason=reason,pnl=net,
                    legs=[dict(side=1,fill_ts=1.,gross_mid=gross,spread=spread,slippage=.2,fee=.5,net=net)])
    def cfg(self):
        return Config(2.,11,1.,.25,.1,10.,10.,300.,120.,.25,11,120000.)
    def test_zero_mid_stop(self):
        d=diagnose([self.fixture()],self.cfg())
        self.assertEqual(d["zero_mid_stop_cost_ge_limit"],1)
        self.assertAlmostEqual(d["filled_pnl"],-12.7)
    def test_elapsed_time_excluded(self):
        d=diagnose([self.fixture(end=1.001)],self.cfg())
        self.assertEqual(d["same_timestamp_stop"],0)
    def test_nonzero_mid_excluded(self):
        d=diagnose([self.fixture(gross=-1.)],self.cfg())
        self.assertEqual(d["same_timestamp_stop"],1)
        self.assertEqual(d["zero_mid_stop_cost_ge_limit"],0)
    def test_nonstop_excluded(self):
        d=diagnose([self.fixture(reason="timeout")],self.cfg())
        self.assertEqual(d["stop"],0)
