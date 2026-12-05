import unittest
from checkpoint_lineage import compare_inventory, compare_holds, warmup_recoveries

class LineageTests(unittest.TestCase):
    def test_additive_inventory(self):
        self.assertEqual(compare_inventory({"a":"1"},{"a":"1","b":"2"}),
                         {"preserved":1,"added":1})
    def test_missing_changed_and_empty_baseline(self):
        for old,new in (({"a":"1"},{}),({"a":"1"},{"a":"2"}),({},{"a":"1"})):
            with self.subTest(old=old,new=new):
                with self.assertRaises(ValueError):
                    compare_inventory(old,new)
    def test_hold_history_append_only(self):
        old={"a":{"reason":"DATA_VALIDATION"}}
        self.assertEqual(compare_holds(old,{**old,"b":{"reason":"TIMEOUT"}}),
                         {"preserved":1,"added":1})
    def test_hold_removal_or_retry_reset_rejected(self):
        old={"a":{"reason":"TIMEOUT","transient_retries":1}}
        for new in ({},{"a":{"reason":"TIMEOUT","transient_retries":0}},
                    {"a":{"reason":"DATA_VALIDATION"}}):
            with self.subTest(new=new):
                with self.assertRaises(ValueError):
                    compare_holds(old,new)

class RecoveryTests(unittest.TestCase):
    key="XAUUSD|2024-01-09T23"
    base="warmup-workspace/cache/XAUUSD/2024-01-09T23/2024-01-09T23"
    prior={"symbol":"XAUUSD","hour_utc":"2024-01-09T23","reason":"HTTP_TRANSIENT",
           "failure":{"schema_version":1,"stage":"fetch","category":"HTTP_TRANSIENT",
                      "http_status":503,"retry_candidate":True}}

    def test_recovery_requires_new_pair(self):
        q={self.base+".csv":"a",self.base+".manifest.json":"b"}
        out=warmup_recoveries({self.key:self.prior},{},{},q)
        self.assertEqual(len(out["recovery_compatible"]),1)
        self.assertEqual(out["recovery_compatible"][0]["prior"],self.prior)
        for old,new in (({},{}),({}, {self.base+".csv":"a"}),(q,q)):
            with self.subTest(old=old,new=new),self.assertRaises(ValueError):
                warmup_recoveries({self.key:self.prior},{},old,new)

    def test_counter_increment_only(self):
        prior=dict(self.prior,transient_retries=1)
        current=dict(prior,transient_retries=2)
        out=warmup_recoveries({self.key:prior},{self.key:current},{},{})
        self.assertEqual(len(out["retry_counter_advanced"]),1)
        for n in (0,3):
            with self.subTest(n=n),self.assertRaises(ValueError):
                warmup_recoveries({self.key:prior},
                    {self.key:dict(prior,transient_retries=n)},{},{})

    def test_quality_failure_and_exhausted_retry_not_cleared(self):
        q={self.base+".csv":"a",self.base+".manifest.json":"b"}
        for prior in (dict(self.prior,reason="DATA_VALIDATION"),
                      dict(self.prior,transient_retries=2)):
            with self.subTest(prior=prior),self.assertRaises(ValueError):
                warmup_recoveries({self.key:prior},{},{},q)

    def test_changed_failure_requires_manual_audit(self):
        prior=self.prior
        current=dict(prior,transient_retries=1,reason="TIMEOUT")
        with self.assertRaises(ValueError):
            warmup_recoveries({self.key:prior},{self.key:current},{},{})

if __name__=="__main__":
    unittest.main()
