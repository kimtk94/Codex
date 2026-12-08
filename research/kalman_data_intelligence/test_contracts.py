import unittest,sys,pathlib
import numpy as np
import pandas as pd
from pit import parse_facts,asof_annual,vintage_asof,ISSUERS
from forward_contract import digest,validate
from ablation import paired,cohorts,MASKS,FULL
from macro_experiment import merge_rates

class Contracts(unittest.TestCase):
    def test_facts_require_matching_accession_and_period(self):
        sym="AAPL";acc="test";sub={acc:{"form":"10-K","filingDate":"2019-02-01","reportDate":"2018-12-31","acceptanceDateTime":"2019-02-02T01:00:00Z"}}
        t={"accn":acc,"form":"10-K","filed":"2019-02-01","end":"2018-12-31"}
        def tag(v,flow=False):return {"units":{"USD":[{**t,"val":v,**({"start":"2018-01-01"} if flow else {})}]}}
        d={"cik":ISSUERS[sym],"facts":{"us-gaap":{"Assets":tag(100),"StockholdersEquity":tag(50),"NetIncomeLoss":tag(10,True),"Revenues":tag(80,True)}}}
        a=parse_facts(sym,d,sub)
        self.assertEqual(len(a),1);self.assertEqual(str(a.iloc[0].available_date.date()),"2019-02-03")
        self.assertIsNone(asof_annual(a,"2019-02-02"))
        self.assertAlmostEqual(asof_annual(a,"2019-02-03")["return_on_assets"],.1)
        d["facts"]["us-gaap"]["Assets"]["units"]["USD"].append({**t,"val":101})
        self.assertTrue(parse_facts(sym,d,sub).empty)
    def test_revision_not_known_early(self):
        a=pd.DataFrame({"accn":["a","b","c"],"period_end":pd.to_datetime(["2018-12-31","2018-12-31","2019-12-31"]),"available_date":pd.to_datetime(["2019-02-01","2020-01-01","2020-02-01"]),"revenue":[100.,120.,150.]})
        self.assertEqual(asof_annual(a,"2019-12-31")["revenue"],100)
        self.assertEqual(asof_annual(a,"2020-01-01")["revenue"],120)
        self.assertAlmostEqual(asof_annual(a,"2020-02-01")["revenue_growth"],.25)
    def test_vintage_revisions(self):
        a=pd.DataFrame({"series":["x","x"],"observation_date":["2019-01-01"]*2,"vintage_date":["2019-02-01","2019-03-01"],"value":[1,2]})
        self.assertEqual(vintage_asof(a,"2019-03-01").iloc[0].value,1)
        self.assertEqual(vintage_asof(a,"2019-03-02").iloc[0].value,2)
    def test_rates_strictly_prior_and_stale(self):
        d=pd.date_range("2020-01-01",periods=30)
        rates=pd.DataFrame({"date":d,"m3":1.,"y2":2.,"y10":np.arange(30.)})
        p=pd.DataFrame({"signal_date":[d[-1],d[-1]+pd.Timedelta(days=9)],"symbol":["A","A"]})
        z=merge_rates(p,rates)
        self.assertEqual(len(z),1);self.assertEqual(z.iloc[0].y10,28)
    def test_matched_ablation(self):
        a=pd.DataFrame({"signal_date":pd.to_datetime(["2020-01-01","2020-01-02"]),"symbol":["A","A"],"target":[0,1],"p":[.2,.8]})
        b=a.copy();b.p=.5
        self.assertAlmostEqual(paired(a,b)["delta_brier"],-.21)
        with self.assertRaises(AssertionError):paired(a,b.iloc[:1])
        self.assertEqual(len(MASKS),9);self.assertEqual(len(MASKS["drop_kalman"]),len(FULL)-1)
    def test_cohort_monotonic(self):
        p=pd.DataFrame({"signal_date":pd.to_datetime(["2020-01-01"]*3),"symbol":["A","B","C"]})
        a=p.assign(seasoned=[True,True,False],liquid=[True,False,True],nonshadow=[False,True,True])
        self.assertEqual([len(v) for v in cohorts(p,a).values()],[3,2,1,0])
    def test_forward_contract(self):
        r={"kind":"seal","signal_id":"fixture","recorded_at":"2020-01-02T22:00:00Z","observed_close":"2020-01-02T21:00:00Z","planned_open":"2020-01-03T14:30:00Z","planned_exit":"2020-01-06T21:00:00Z","receipt_id":"a","previous_sha256":"0"*64,"model_sha256":"1"*64,"data_sha256":"2"*64,"probability":.55}
        r["sha256"]=digest(r)
        ext={"a":{"record_sha256":r["sha256"],"captured_at":r["recorded_at"]}}
        self.assertEqual(validate([r],ext)["sealed"],1)
        with self.assertRaises(ValueError):validate([r],{})
        s={**r,"recorded_at":"2020-01-03T15:00:00Z"};s["sha256"]=digest(s)
        with self.assertRaises(ValueError):validate([s],{"a":{"record_sha256":s["sha256"],"captured_at":s["recorded_at"]}})
        q={"kind":"settle","signal_id":"fixture","recorded_at":"2020-01-06T22:00:00Z","receipt_id":"b","previous_sha256":r["sha256"],"seal_sha256":r["sha256"],"outcome_source_sha256":"3"*64,"net_return":.01};q["sha256"]=digest(q)
        ext["b"]={"record_sha256":q["sha256"],"captured_at":q["recorded_at"]}
        self.assertEqual(validate([r,q],ext)["settled"],1)
if __name__=="__main__":unittest.main()
