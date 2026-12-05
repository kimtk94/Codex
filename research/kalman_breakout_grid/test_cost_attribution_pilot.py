import unittest
from cost_attribution_pilot import reconcile

class CostAttributionPilotTests(unittest.TestCase):
    def fixture(self):
        b=dict(pnl=-1.,legs=[dict(side=1,gross_mid=1.,spread=1.,slippage=.5,fee=.5,net=-1.)])
        return dict(placements=1,fills=1,net_pnl=-1.),[b],dict(placements=1,fills=1,pnl=-1.)
    def test_cost_overrun(self):
        r,t,c=self.fixture()
        x=reconcile(r,t,c)
        self.assertEqual(x["cost_overrun"],1)
        self.assertEqual(x["negative_mid_move"],0)
        self.assertEqual(x["pnl"],-1.)
    def test_negative_move(self):
        r,t,c=self.fixture()
        t[0]["legs"][0].update(gross_mid=-1.,net=-3.)
        t[0]["pnl"]=r["net_pnl"]=c["pnl"]=-3.
        self.assertEqual(reconcile(r,t,c)["negative_mid_move"],1)
    def test_control_mismatch(self):
        r,t,c=self.fixture()
        c["pnl"]=0
        with self.assertRaises(ValueError):
            reconcile(r,t,c)
    def test_empty_not_win(self):
        x=reconcile(dict(placements=1,fills=0,net_pnl=0),[dict(pnl=0,legs=[])],dict(placements=1,fills=0,pnl=0))
        self.assertEqual(x["wins"],0)
        self.assertEqual(x["filled_baskets"],0)
