import unittest
from replay_archives import summarize, grid_summary

class ReplayTests(unittest.TestCase):
    def test_filter_denominators_and_cost(self):
        e={"side":1,"features":{"kalman_slope_bps":1,"er_5min":.6},
           "prior_features":{"kalman_slope_bps":0,"er_5min":0},
           "labels":{"30":{"status":"OBSERVED","quote_return_bps":1.5,"reverted":False}}}
        h={"side":-1,"features":{"kalman_slope_bps":1,"er_5min":.2},"prior_features":{"kalman_slope_bps":-1,"er_5min":.6},"labels":{}}
        r=summarize([e,h])
        self.assertEqual(r["all"]["30"]["hold"],1)
        self.assertEqual(r["aligned_kalman"]["30"]["signals"],1)
        self.assertAlmostEqual(r["all"]["30"]["mean_after_assumed_extra_0_7bp"],.8)
        self.assertIsNone(r["all"]["300"]["mean_quote_bps"])
        self.assertEqual(r["prior_kalman"]["30"]["signals"],1)
        self.assertEqual(r["prior_kalman"]["30"]["observed"],0)
        self.assertEqual(r["all"]["30"]["cost_sensitivity_bps"]["3.0"],-1.5)

    def test_independent_hour_grid_summary(self):
        s={"step_bps":1.,"fee_bps_side":.25,"slippage_bps_side":.1,
           "net_pnl":2.,"max_drawdown":.01,"fills":3,"baskets":2}
        t=dict(s,net_pnl=-3.,max_drawdown=.02)
        r=grid_summary([{"scenarios":[s]},{"scenarios":[t]}])[0]
        self.assertEqual(r["hours"],2)
        self.assertEqual(r["sum_independent_hour_pnl"],-1.)
        self.assertEqual(r["positive_hours"],1)
        self.assertEqual(r["total_fills"],6)
        self.assertEqual(r["worst_hour_mdd"],.02)
