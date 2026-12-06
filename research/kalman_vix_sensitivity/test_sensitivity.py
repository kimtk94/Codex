"""Research-only calendar alignment contracts."""
import unittest
import numpy as np
import pandas as pd
from sensitivity import cmp,pa

class AlignmentContracts(unittest.TestCase):
    def fixture(self,missing=False):
        sessions=pd.to_datetime(["2024-07-02","2024-07-03","2024-07-05","2024-07-08"])
        dates=pd.to_datetime(["2024-07-02","2024-07-03","2024-07-04","2024-07-05","2024-07-08"])
        bars={s:pd.DataFrame({"close":[100.,101.,102.,103.]},index=sessions) for s in pa.CONTEXT}
        bars["^VIX"]=pd.DataFrame({"close":[11.,np.nan if missing else 12.,np.nan,13.,14.]},index=dates)
        return sessions,bars

    def test_actual_prior_exchange_close_not_placeholder(self):
        sessions,bars=self.fixture()
        old=pa.context(bars).vix_lag.reindex(sessions)
        new=pa.context({s:x.reindex(sessions) for s,x in bars.items()}).vix_lag
        self.assertTrue(pd.isna(old.iloc[2]))
        self.assertEqual(new.iloc[2],12.)
        self.assertEqual(new.iloc[3],13.)
        self.assertEqual(cmp(old,new)["missing_restored"],1)

    def test_missing_real_exchange_session_remains_missing(self):
        sessions,bars=self.fixture(missing=True)
        new=pa.context({s:x.reindex(sessions) for s,x in bars.items()}).vix_lag
        self.assertTrue(pd.isna(new.iloc[2]))
        self.assertEqual(new.iloc[3],13.)

    def test_finite_nonexchange_placeholder_not_used(self):
        sessions,bars=self.fixture()
        bars["^VIX"].loc[pd.Timestamp("2024-07-04"),"close"]=99.
        old=pa.context(bars).vix_lag.reindex(sessions)
        new=pa.context({s:x.reindex(sessions) for s,x in bars.items()}).vix_lag
        self.assertEqual(old.iloc[2],99.)
        self.assertEqual(new.iloc[2],12.)
        self.assertEqual(cmp(old,new)["changed_finite"],1)

    def test_future_close_change_cannot_change_current_lag(self):
        sessions,bars=self.fixture()
        a=pa.context({s:x.reindex(sessions) for s,x in bars.items()}).vix_lag
        bars["^VIX"].loc[sessions[-1],"close"]=200.
        b=pa.context({s:x.reindex(sessions) for s,x in bars.items()}).vix_lag
        pd.testing.assert_series_equal(a,b)

    def test_misaligned_series_rejected(self):
        a=pd.Series([1.,2.],index=pd.to_datetime(["2024-07-03","2024-07-05"]))
        with self.assertRaisesRegex(ValueError,"index mismatch"):
            cmp(a,a.iloc[::-1])

if __name__=="__main__":unittest.main()
