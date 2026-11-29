import unittest
from baseline import Tick
from event_study import study

def series(end=720,reverse=False):
    return [Tick(t,(101 if t>=360 and not (reverse and t>=450) else 100)-.01,
                   (101 if t>=360 and not (reverse and t>=450) else 100)+.01)
            for t in range(end+1)]

class EventTests(unittest.TestCase):
    def test_causal_entry_and_horizons(self):
        e=study(series())["events"][0]
        self.assertEqual(e["signal_utc"],420)
        self.assertEqual(e["entry_utc"],420)
        self.assertEqual(e["labels"]["300"]["status"],"OBSERVED")
        self.assertLess(e["labels"]["300"]["quote_return_bps"],0)

    def test_truncation_preserves_event_and_holds_label(self):
        e=study(series(430))["events"][0]
        self.assertEqual(e["signal_utc"],420)
        self.assertEqual(e["labels"]["30"]["status"],"HOLD")

    def test_false_breakout(self):
        e=study(series(reverse=True))["events"][0]
        self.assertTrue(e["labels"]["30"]["reverted"])

    def test_gap_is_not_interpolated(self):
        e=study([t for t in series() if not 425<=t.ts<=440])["events"][0]
        self.assertEqual(e["labels"]["30"]["status"],"HOLD")

    def test_flat_series_no_events(self):
        self.assertEqual(study([Tick(t,99.99,100.01) for t in range(721)])["events"],[])
