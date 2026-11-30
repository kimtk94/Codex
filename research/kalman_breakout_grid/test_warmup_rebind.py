import unittest
from warmup_rebind import compare_readiness

def row(status,present=False):
    return dict(symbol="X",hour_utc="2024-01-01T01",status=status,target_present=present)
class RebindTests(unittest.TestCase):
    def test_new_target(self):
        a=dict(rows=[row("HOLD_MISSING")])
        b=dict(rows=[row("READY_UNCERTIFIED",True)])
        self.assertEqual(compare_readiness(a,b),dict(new_target_present=1,ready_added=1,ready_preserved=0))
    def test_prior_ready(self):
        a=dict(rows=[row("READY_UNCERTIFIED",True)])
        self.assertEqual(compare_readiness(a,a)["ready_preserved"],1)
        with self.assertRaises(ValueError):
            compare_readiness(a,dict(rows=[row("HOLD_MISSING",True)]))
    def test_removed_target(self):
        with self.assertRaises(ValueError):
            compare_readiness(dict(rows=[row("HOLD_MISSING",True)]),dict(rows=[row("HOLD_MISSING")]))
    def test_inventory(self):
        with self.assertRaises(ValueError):
            compare_readiness(dict(rows=[row("HOLD_MISSING")]),dict(rows=[]))
