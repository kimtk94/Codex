import unittest
from baseline import Tick, Config, simulate
from warmup_sensitivity import evaluate, fixture, LENGTHS, EXIT_LATENCIES_MS, LATENCY_RULES
from indicator_gate import RULES
from adaptive_pilot import COST_PROFILES

class WarmupSensitivityTests(unittest.TestCase):
    def test_equal_scored_minutes(self):
        v=evaluate(*fixture("reversal"))
        self.assertEqual(v["scored_minutes"],60)
        self.assertEqual(v["scored_ticks"],180)
        self.assertEqual(len(v["scenarios"]),len(LENGTHS)*len(RULES)*len(COST_PROFILES))
        self.assertTrue(all(len(v["snapshots"][n])==60 for n in LENGTHS))

    def test_flat_invariant(self):
        v=evaluate(*fixture("flat"))
        for row in v["comparisons"]:
            self.assertTrue(all(x==0 for x in row["gate_disagreements"].values()))
            self.assertTrue(all(abs(x)<1e-10 for x in row["mean_abs_delta"].values()))

    def test_control_invariant(self):
        v=evaluate(*fixture("reversal"))
        for fee,slip in COST_PROFILES:
            rows=[r for r in v["scenarios"] if r["rule"]=="control" and r["fee"]==fee and r["slip"]==slip]
            self.assertEqual(len({(r["pnl"],r["fills"],r["placements"]) for r in rows}),1)

    def test_future_prefix_invariance(self):
        parts,h=fixture("oscillation")
        a=evaluate(parts,h)
        parts[2]=[t if i<90 else Tick(t.ts,t.bid*1.01,t.ask*1.01) for i,t in enumerate(parts[2])]
        b=evaluate(parts,h)
        for n in LENGTHS:
            self.assertEqual(a["snapshots"][n][:30],b["snapshots"][n][:30])

    def test_initialization_changes_features(self):
        v=evaluate(*fixture("reversal"))
        self.assertGreater(v["comparisons"][1]["mean_abs_delta"]["adx"],0)

    def test_gap_rejected(self):
        parts,h=fixture("oscillation")
        del parts[1][0:3]
        with self.assertRaises(ValueError):
            evaluate(parts,h)


    def test_exit_latency_observed_quote_and_zero_parity(self):
        ticks=[Tick(0,99.95,100.05),Tick(.1,101.,101.1),
               Tick(.2,102.5,102.6),Tick(.3,101.9,102.),Tick(.5,100.5,100.6)]
        cfg=Config(1.,1,1.,0.,0.,1.,10.,5.,1.,.25,1,1000.)
        self.assertEqual(simulate(ticks,cfg),simulate(ticks,cfg,exit_latency_ms=0))
        delayed=simulate(ticks,cfg,exit_latency_ms=250)
        self.assertEqual(delayed["exit_requests"],[dict(intent_ts=.2,reason="take",exit_ts=.5,censored=False)])
        self.assertEqual(delayed["fills"],1)
        self.assertAlmostEqual(delayed["net_pnl"],-.6)
        self.assertGreater(delayed["max_drawdown"],0)

    def test_latency_censor_and_validation(self):
        ticks=[Tick(0,99.95,100.05),Tick(.1,101.,101.1),Tick(.2,102.5,102.6)]
        cfg=Config(1.,1,1.,0.,0.,1.,10.,5.,1.,.25,1,1000.)
        v=simulate(ticks,cfg,exit_latency_ms=1000)
        self.assertEqual(v["latency_censored"],1)
        self.assertEqual(v["baskets"][0]["reason"],"latency_censored")
        self.assertTrue(v["exit_requests"][0]["censored"])
        for invalid in (-1,float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                simulate(ticks,cfg,exit_latency_ms=invalid)

    def test_latency_sweep_and_cost_accounting(self):
        v=evaluate(*fixture("oscillation"),latency_stress=True)
        rows=v["exit_latency"]
        self.assertEqual(len(rows),len(EXIT_LATENCIES_MS)*len(LATENCY_RULES)*len(COST_PROFILES))
        self.assertTrue(all(r["same_path"] and r["delta_pnl"]==0 for r in rows if r["delay_ms"]==0))
        for r in rows:
            for x in r["exit_requests"]:
                if not x["censored"]:
                    self.assertGreaterEqual(x["exit_ts"]-x["intent_ts"]+1e-9,r["delay_ms"]/1000)
        for p in v["cost_paths"]:
            self.assertLessEqual(p["direct_cost_delta"],0)
            self.assertAlmostEqual(p["direct_cost_delta"]+p["path_residual"],p["high_pnl"]-p["low_pnl"])
            if p["same_path"]:
                self.assertAlmostEqual(p["path_residual"],0)

    def test_optional_cost_adx_latency_preserves_frozen_results(self):
        parts,h=fixture("oscillation")
        old=evaluate(parts,h,latency_stress=True)
        extra=evaluate(parts,h,latency_stress=True,latency_rules=(*LATENCY_RULES,"cost2_adx"))
        rows=extra["exit_latency"]
        added=[r for r in rows if r["rule"]=="cost2_adx"]
        self.assertEqual(len(added),len(EXIT_LATENCIES_MS)*len(COST_PROFILES))
        self.assertTrue(all(r["same_path"] and r["delta_pnl"]==0 for r in added if r["delay_ms"]==0))
        extra["exit_latency"]=[r for r in rows if r["rule"] in LATENCY_RULES]
        self.assertEqual(old,extra)
        for rules in (("unknown",),("cost2_adx","cost2_adx")):
            with self.assertRaises(ValueError):
                evaluate(parts,h,latency_stress=True,latency_rules=rules)

    def test_kalman_warmup_cap_and_prefix(self):
        parts,h=fixture("oscillation")
        a=evaluate(parts,h)["kalman_warmup"]
        self.assertEqual(a["status"],"DESCRIPTIVE_ONLY")
        self.assertEqual(len(a["snapshots"][34]),60)
        self.assertEqual(a["snapshots"][60],a["snapshots"][120])
        self.assertEqual(a["comparisons"][2]["slope_sign_disagreements"],0)
        self.assertTrue(all(v==0 for v in a["comparisons"][2]["max_abs_delta"].values()))
        parts[2]=[t if i<90 else Tick(t.ts,t.bid*1.01,t.ask*1.01) for i,t in enumerate(parts[2])]
        b=evaluate(parts,h)["kalman_warmup"]
        for n in LENGTHS:
            self.assertEqual(a["snapshots"][n][:30],b["snapshots"][n][:30])

if __name__=="__main__":
    unittest.main()
