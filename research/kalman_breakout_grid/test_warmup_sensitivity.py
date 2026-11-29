import unittest
from baseline import Tick
from warmup_sensitivity import evaluate, fixture, LENGTHS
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

if __name__=="__main__":
    unittest.main()
