import unittest
from baseline import Tick
from adaptive_pilot import prior_atr
from cost_gate import ratio, paired


def quotes():
    return [Tick(60 * i + j * 10, 100 + .01 * i + .005 * j,
                 100.001 + .01 * i + .005 * j)
            for i in range(60) for j in range(6)]


class CostGateTests(unittest.TestCase):
    def test_round_trip_cost_and_zero(self):
        self.assertAlmostEqual(ratio(2., .6, .25, .1), 2 / 1.3)
        self.assertIsNone(ratio(2., 0., 0., 0.))
        with self.assertRaises(ValueError):
            ratio(1., -1., 0., 0.)

    def test_prior_atr_excludes_current_and_future(self):
        ticks = quotes()
        past = [t for t in ticks if t.ts < 1200]
        modified = [t if t.ts < 1200 else Tick(t.ts, t.bid * 2, t.ask * 2)
                    for t in ticks]
        self.assertEqual(prior_atr(ticks)[20], prior_atr(modified)[20])
        self.assertEqual(prior_atr(ticks)[19], prior_atr(past)[19])

    def test_paired_controls_and_no_trade(self):
        rows = paired(quotes(), (0., 1e9))
        self.assertEqual(len(rows), 4)
        for v in rows:
            if v["threshold"]:
                self.assertEqual(v["trade_status"], "NO_PLACEMENT")
                self.assertEqual(v["pnl"], 0.)
                self.assertGreater(v["gate_reject"], 0)
            else:
                self.assertEqual(v["gate_reject"], 0)
                self.assertGreater(v["placements"], 0)

    def test_sparse_rejected(self):
        with self.assertRaises(ValueError):
            paired(quotes()[:12])


if __name__ == "__main__":
    unittest.main()
