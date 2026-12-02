import unittest
import numpy as np
import pandas as pd
from intensity import input_masks,expand_count_lots

class IntensityContracts(unittest.TestCase):
    def setUp(self):
        self.cal=pd.bdate_range("2024-01-01",periods=20)
        self.days=self.cal[12:16]
        self.prices={"SPY":pd.DataFrame({"close":np.arange(20)+100.},index=self.cal),
                     "SMH":pd.DataFrame({"close":np.arange(20)*2+100.},index=self.cal),
                     "^VIX":pd.DataFrame({"close":30.-np.arange(20)*.2},index=self.cal)}
        self.count=pd.Series([0,1,2,5],index=self.days)

    def test_future_perturbation(self):
        a,*_=input_masks(self.count,self.prices,self.days)
        for p in self.prices.values():
            p.loc[self.days[-1]:,"close"]*=100
        b,*_=input_masks(self.count,self.prices,self.days)
        for key in a:
            pd.testing.assert_series_equal(a[key],b[key])

    def test_missing_vix_abstains(self):
        self.prices["^VIX"].loc[self.cal[12],"close"]=np.nan
        m,*_=input_masks(self.count,self.prices,self.days)
        self.assertFalse(m["VIX1_FALL"].iloc[1])
        self.assertFalse(m["VIX5_FALL"].iloc[1])

    def test_count_lots(self):
        m,*_=input_masks(self.count,self.prices,self.days)
        self.assertEqual(m["BREADTH_GE2"].tolist(),[False,False,True,True])
        self.assertEqual(m["BREADTH_GE3"].tolist(),[False,False,False,True])
        r=[{"symbol":"LOT_"+str(i),"signal_date":d} for i,d in enumerate(self.days)]
        out=expand_count_lots(r,self.count)
        self.assertEqual(len(out),6)
        self.assertEqual(len({x["symbol"] for x in out}),6)

if __name__=="__main__":
    unittest.main()
