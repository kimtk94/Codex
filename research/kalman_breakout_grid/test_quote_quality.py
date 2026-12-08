import unittest
import tempfile
from pathlib import Path
from baseline import Tick
from backfill_runner import run
from test_backfill_runner import fake
from quote_quality import metrics, report


class QuoteQualityTests(unittest.TestCase):
    def test_coverage_and_spread(self):
        rows = [Tick(i * 60, 99, 101) for i in range(60)]
        result = metrics(rows, 0)
        self.assertEqual(result["minute_coverage"], 60)
        self.assertEqual(result["median_spread_bps"], 200)
        self.assertEqual(result["p95_spread_bps"], 200)
        self.assertEqual(result["mid_range_bps"], 0)
        self.assertEqual(result["coverage_flag"], "PILOT_COVERAGE_ONLY")

    def test_sparse_edges_and_same_timestamp(self):
        result = metrics([Tick(200, 100, 100), Tick(200, 100, 100)], 0)
        self.assertEqual(result["same_timestamp_pairs"], 1)
        self.assertEqual(result["max_gap_including_edges_seconds"], 3400)
        self.assertIsNone(result["range_to_median_spread"])
        self.assertEqual(result["coverage_flag"], "HOLD_SPARSE")

    def test_timestamp_reject(self):
        with self.assertRaises(ValueError):
            metrics([Tick(60, 100, 101), Tick(0, 100, 101)], 0)
        with self.assertRaises(ValueError):
            metrics([Tick(3600, 100, 101)], 0)

    def test_report_matches_restored_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, 2, downloader=fake)
            result = report(root)
            self.assertEqual(result["total_ticks"], 2)
            self.assertEqual(len(result["rows"]), 2)
            self.assertTrue(all(r["data_status"] == "UNCERTIFIED" for r in result["rows"]))


if __name__ == "__main__":
    unittest.main()
