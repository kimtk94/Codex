import unittest
from baseline import Tick
from warmup_sensitivity import fixture
from kalman_direction_paired import evaluate
from regime_features import prior_features
from directional_grid import direction

class KalmanDirectionPairedTests(unittest.TestCase):
    def test_flat_zero_slope_and_no_directional_orders(self):
        parts,hour=fixture("flat")
        r=evaluate(parts,hour)
        self.assertEqual(r["scored_minutes"],60)
        self.assertTrue(all(x==0 for x in r["slopes"].values()))
        self.assertTrue(all(v["placements"]==0 for v in r["scenarios"] if v["model"]=="kalman_sign"))
    def test_completed_bar_causality_and_frozen_direction(self):
        parts,hour=fixture("reversal")
        a=evaluate(parts,hour)
        for v in a["scenarios"]:
            if v["model"]=="kalman_sign":
                for b in v["path"]["baskets"]:
                    slope=a["slopes"][int(b["start"]//60)]
                    self.assertTrue(all(side==((slope>0)-(slope<0)) for side,_ in b["fills"]))
        ticks=[t for p in parts for t in p]
        minute=int(parts[2][0].ts//60)+20
        x=prior_features(ticks)[minute]
        modified=[Tick(t.ts,t.bid*1.1,t.ask*1.1) if int(t.ts//60)>=minute else t for t in ticks]
        self.assertEqual(x,prior_features(modified)[minute])
