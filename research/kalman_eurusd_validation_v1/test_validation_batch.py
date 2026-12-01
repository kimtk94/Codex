import datetime as dt
import unittest
import validation_batch as b
import kalman_eurusd_session_engine_v1 as e

NOW=dt.datetime(2026,12,30,17,tzinfo=dt.timezone.utc)
class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dates=b.contract(NOW)
        cls.flat=e.replay(e.fixture("flat"))
        cls.trend=e.replay(e.fixture("trend"))
    def batch(self,values):
        return b.summarize(dict(zip(self.dates,values)),self.dates,NOW)
    def test_early_lock(self):
        with self.assertRaisesRegex(ValueError,"WINDOW_OPEN"):b.contract(NOW-dt.timedelta(hours=2))
    def test_date_inventory(self):
        with self.assertRaisesRegex(ValueError,"DATE_INVENTORY"):b.summarize({},self.dates,NOW)
    def test_oos_date(self):
        with self.assertRaisesRegex(ValueError,"DATE_INVENTORY"):b.summarize({},self.dates[:-1]+["2026-12-31"],NOW)
    def test_flat(self):
        r=self.batch([self.flat]*20)
        self.assertEqual(r["diagnostic_decision"],"HOLD_INSUFFICIENT")
        self.assertEqual(r["scenarios"]["mid"]["net"],0)
        self.assertEqual(r["scenarios"]["mid"]["bootstrap95"],[0,0])
    def test_trend(self):
        r=self.batch([self.trend]*20)
        self.assertEqual(r["diagnostic_decision"],"STOP_NONPOSITIVE")
        self.assertEqual(r["scenarios"]["mid"]["trades"],540)
        self.assertLess(r["scenarios"]["mid"]["net"],0)
        self.assertFalse(r["oos_authorized"])
    def test_missing_not_zero(self):
        r=self.batch([self.trend]*14+[None]*6)
        self.assertEqual(r["eligible_dates"],14)
        self.assertEqual(len(r["excluded"]),6)
        self.assertEqual(r["diagnostic_decision"],"HOLD_INSUFFICIENT")
    def test_execution_hold(self):
        r=self.batch([self.flat]*19+[{"status":"EXECUTION_HOLD"}])
        self.assertEqual(r["eligible_dates"],19)
        self.assertEqual(r["excluded"][self.dates[-1]],"EXECUTION_HOLD")
    def test_boundaries(self):
        self.assertEqual(b.decision(15,25,10,9),"VALIDATION_CRITERIA_MET_NOT_APPROVED")
        self.assertEqual(b.decision(15,25,10,10),"STOP_NONPOSITIVE")
        self.assertEqual(b.decision(15,24,10,0),"HOLD_INSUFFICIENT")
    def test_metrics_tamper(self):
        import copy
        v=copy.deepcopy(self.trend);v["metrics"]["mid"]["net"]=999
        with self.assertRaisesRegex(ValueError,"METRIC_MISMATCH"): self.batch([v]*20)
    def test_fixture_only(self):
        d=dict.fromkeys(self.dates,"provider")
        with self.assertRaisesRegex(ValueError,"FIXTURE_ONLY"):b.run_fixture(d,NOW)
    def test_bootstrap_reproducible(self):
        x=[self.trend]+[self.flat]*19
        self.assertEqual(self.batch(x),self.batch(x))
if __name__=="__main__":unittest.main()
