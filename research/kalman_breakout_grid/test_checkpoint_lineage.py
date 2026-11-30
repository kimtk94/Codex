import unittest
from checkpoint_lineage import compare_inventory, compare_holds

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

if __name__=="__main__":
    unittest.main()
