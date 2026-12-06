import unittest
from da_integration_guard import classify, audit


class Tests(unittest.TestCase):
    def check(self, p=None, e=None, depth=False):
        return classify(dict(p=p if p is not None else [.01]*6,
                             effect=e if e is not None else [1.]*6),
                        depth_confounded=depth, alpha=.05)

    def test_confounded_overrides_consensus(self):
        a = self.check(depth=True)
        self.assertTrue(a['unanimous'])
        self.assertEqual(a['status'], 'BLOCK_DEPTH_CONFOUNDING')

    def test_reference_change(self):
        self.assertEqual(self.check(p=[.01]*3+[.8]*3)['status'], 'SENSITIVE')
        self.assertTrue(self.check(e=[1]*3+[-1]*3)['reference_sensitive'])

    def test_pseudocount(self):
        self.assertTrue(self.check(p=[.01,.1,.01]*2)['pseudocount_sensitive'])
        self.assertTrue(self.check(e=[1,0,1]*2)['pseudocount_sensitive'])

    def test_concordance_not_authorization(self):
        a = self.check()
        self.assertEqual(a['status'], 'CONCORDANT_DESCRIPTIVE')
        self.assertEqual(a['host_inference'], 'DENY')
        self.assertEqual(a['absolute_abundance_claim'], 'DENY')

    def test_inconclusive(self):
        self.assertEqual(self.check(p=[.2]*6)['status'], 'INCONCLUSIVE')

    def test_invalid(self):
        for p in ([.01]*5,[float('nan')]*6,[True]*6,[1.1]*6):
            with self.assertRaises(ValueError): self.check(p=p)
        with self.assertRaises(ValueError): self.check(e=[float('inf')]*6)
        with self.assertRaises(ValueError): self.check(depth='unknown')

    def test_pin(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'audit.json'; p.write_text('{}')
            with self.assertRaises(ValueError): audit(p)

if __name__ == '__main__': unittest.main()
