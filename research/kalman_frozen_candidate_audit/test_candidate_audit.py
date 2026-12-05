"""Offline contracts for frozen historical candidate parity."""
import unittest
import pandas as pd
import numpy as np
import exchange_calendars as xc
import candidate_audit as audit

class CalendarContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        e=xc.get_calendar("XNYS",start="2023-12-01",end="2027-01-10")
        cls.cal=e.sessions_in_range("2024-11-25","2025-01-10")
        cls.dates=audit.schedule(cls.cal)

    def candidates(self, offsets, symbol="AAPL"):
        return pd.DataFrame({"symbol":symbol,"signal_date":self.cal[offsets],
            "score":.7,"scale":.5})

    def test_holiday_and_early_close_count_as_exchange_sessions(self):
        r=self.dates.loc[pd.Timestamp("2024-11-27")]
        self.assertEqual(str(r.entry_date.date()),"2024-11-29")
        self.assertEqual(str(r.exit_date.date()),"2024-12-04")

    def test_strict_gap_and_same_day_exit_not_reused(self):
        r=audit.choose(self.candidates([0,1,4,5,6,10]),self.dates)
        self.assertEqual(list(r.signal_date),list(self.cal[[0,5,10]]))

    def test_year_boundary_does_not_reset_candidate_lock(self):
        i=self.cal.get_loc(pd.Timestamp("2024-12-30"))
        r=audit.choose(self.candidates([i,i+1,i+2,i+4,i+5]),self.dates)
        self.assertEqual(list(r.signal_date),list(self.cal[[i,i+5]]))

    def test_unsettled_tail_still_has_planned_horizon(self):
        r=audit.choose(self.candidates([len(self.cal)-1]),self.dates)
        self.assertGreater(r.iloc[0].exit_date,self.cal[-1])
        self.assertGreater(r.iloc[0].entry_date,self.cal[-1])

    def test_outcome_columns_rejected(self):
        for name in ("net_return","gross_return","exit_close","entry_open"):
            r=self.candidates([0]);r[name]=.1
            with self.assertRaisesRegex(ValueError,"candidate schema"):audit.choose(r,self.dates)

    def test_duplicate_nonfinite_and_unknown_calendar_rejected(self):
        r=self.candidates([0])
        with self.assertRaisesRegex(ValueError,"duplicate"):audit.choose(pd.concat([r,r]),self.dates)
        r.loc[0,"score"]=np.nan
        with self.assertRaisesRegex(ValueError,"numeric"):audit.choose(r,self.dates)
        r=self.candidates([0]);r.loc[0,"signal_date"]=pd.Timestamp("2024-11-28")
        with self.assertRaisesRegex(ValueError,"calendar missing"):audit.choose(r,self.dates)

    def test_calendar_gap_rejected(self):
        with self.assertRaisesRegex(ValueError,"calendar coverage"):
            audit.schedule(self.cal.delete(2))

    def test_holiday_placeholder_diagnosis_preserves_original_series(self):
        dates=pd.to_datetime(["2024-07-03","2024-07-04","2024-07-05"])
        v=pd.Series([12.,np.nan,13.],index=dates)
        original=v.copy()
        r=audit.lag_diagnostic(v,dates[[0,2]],dates[2],dates[0])
        self.assertEqual(r["vix_previous_row"],"2024-07-04")
        self.assertFalse(r["prior_row_is_exchange_session"])
        self.assertTrue(r["prior_row_close_missing"])
        self.assertTrue(r["actual_prior_exchange_close_available"])
        pd.testing.assert_series_equal(v,original)

if __name__=="__main__":unittest.main()
