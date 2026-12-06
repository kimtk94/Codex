"""Fixed research contracts, not trading recommendations."""
import unittest
import numpy as np
import pandas as pd
from bull_expected import bull_gate,split_panel,fit_predict,select_gap1,metric

class BullExpectedContracts(unittest.TestCase):
    def test_purge_unmatured_labels(self):
        cal=pd.bdate_range("2022-01-03","2024-02-28")
        f=pd.DataFrame({"signal_date":cal,"exit_date":cal+pd.offsets.BDay(4),
                        "spy_above200_lag":1.,"vix_lag":20.,
                        "net_return":np.where(np.arange(len(cal))%2,.01,-.01)})
        tr,te=split_panel(f,2024)
        self.assertTrue(tr.exit_date.lt(pd.Timestamp("2024-01-01")).all())
        self.assertTrue(te.signal_date.ge(pd.Timestamp("2024-01-01")).all())
        self.assertFalse(tr.signal_date.isin(te.signal_date).any())
        self.assertGreater(len(f.loc[f.signal_date.lt(pd.Timestamp("2024-01-01"))]),len(tr))
    def test_original_gate(self):
        f=pd.DataFrame({"spy_above200_lag":[1.,0.,1.,np.nan,1.],"vix_lag":[35.,20.,35.1,20.,np.nan]})
        self.assertEqual(bull_gate(f).tolist(),[True,False,False,False,False])
    def test_test_labels_do_not_affect_predictions(self):
        n=300;x=np.arange(n,dtype=float)
        tr=pd.DataFrame({"f":np.sin(x),"symbol":np.where(x%2,"A","B"),
                         "net_return":np.where(x%3,.02,-.03)})
        te=tr.iloc[:12].copy()
        a=fit_predict(tr,te,["f"])
        te["net_return"]=1000.
        b=fit_predict(tr,te,["f"])
        pd.testing.assert_frame_equal(a,b)
        self.assertTrue(a.p_win.between(0,1).all())
        self.assertTrue(np.isfinite(a).all().all())
    def test_nonoverlap_and_filter_order(self):
        cal=pd.bdate_range("2024-01-01",periods=20)
        x=pd.DataFrame({"symbol":"A","signal_date":cal[:10],"exit_date":cal[4:14],
                        "ridge":[-1.,1.,1.,1.,1.,1.,1.,1.,1.,1.]})
        original=select_gap1(x,cal)
        self.assertEqual(original.index.tolist(),[0,5])
        self.assertEqual(original.loc[original.ridge.gt(0)].index.tolist(),[5])
        self.assertEqual(select_gap1(x.loc[x.ridge.gt(0)],cal).index.tolist(),[1,6])
    def test_same_date_rank_diagnostic(self):
        x=pd.DataFrame({"signal_date":[pd.Timestamp("2024-01-01")]*4,
                         "symbol":list("ABCD"),"ridge":[4.,3.,2.,1.],
                         "net_return":[.04,.03,.02,.01]})
        r=metric(x,"ridge")
        self.assertEqual(r["rank_dates"],1)
        self.assertAlmostEqual(r["equal_date_top3_minus_rest"],.02)
if __name__=="__main__":
    unittest.main()
