import tempfile
import unittest
from pathlib import Path
from baseline import Tick
from backfill_runner import run
from test_backfill_runner import fake
from warmup_readiness import split_block, timestamp, report

H = "2024-01-10T10"
def parts():
    start = timestamp(H)-7200
    return [[Tick(start+i*3600+j*60,100,101) for j in range(60)] for i in range(3)]

class WarmupReadinessTests(unittest.TestCase):
    def test_separate_history_and_score(self):
        h,t = split_block(parts(),H)
        self.assertEqual((len(h),len(t)),(120,60))
        self.assertLess(h[-1].ts,t[0].ts)
        self.assertEqual(t[0].ts,timestamp(H))

    def test_missing_minute(self):
        p = parts()
        del p[1][20]
        with self.assertRaises(ValueError):
            split_block(p,H)

    def test_future_tick_in_history(self):
        p = parts()
        p[1][-1] = p[2][0]
        with self.assertRaises(ValueError):
            split_block(p,H)

    def test_reverse_ticks(self):
        p = parts()
        p[0][2],p[0][3] = p[0][3],p[0][2]
        with self.assertRaises(ValueError):
            split_block(p,H)

    def test_nonfinite_or_crossed_quote(self):
        for bid,ask in [(101,100),(float("nan"),101)]:
            p = parts()
            p[0][0] = Tick(p[0][0].ts,bid,ask)
            with self.assertRaises(ValueError):
                split_block(p,H)

    def test_missing_archive_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root/"training",1,downloader=fake)
            result = report(root/"training",root/"warmup")
            self.assertEqual(result["counts"],dict(HOLD_CALENDAR=35,HOLD_MISSING=325,HOLD_CONTINUITY=0,READY_UNCERTIFIED=0))
            self.assertEqual(result["warmup_pairs"],0)

    def test_unplanned_archive_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root/"training",1,downloader=fake)
            (root/"warmup"/"XAUUSD"/"2026-03-01T00").mkdir(parents=True)
            with self.assertRaises(ValueError):
                report(root/"training",root/"warmup")

if __name__ == "__main__":
    unittest.main()
