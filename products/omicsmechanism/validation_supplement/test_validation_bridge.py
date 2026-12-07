import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import validation_bridge as b

class Bridge(unittest.TestCase):
    def test_design(self):
        d=b.analyze()['design'];self.assertEqual(d['BH']['allocations'],256);self.assertTrue(d['BY']['any_rejection_possible']);self.assertFalse(d['BY']['isolated_minimum_rejection_possible']);self.assertFalse(d['Holm']['any_rejection_possible'])
    def test_longitudinal(self):
        x=b.analyze()['longitudinal'];self.assertEqual(x['matched_rows'],18);self.assertAlmostEqual(x['correlations']['within_time'],1);self.assertLess(x['correlations']['between'],0)
    def test_no_auth(self):
        x=b.analyze();self.assertEqual(x['gates']['external_ingestion'],'DENY');self.assertFalse(x['longitudinal']['causal_inference_authorized']);self.assertTrue(all(not d['scientific_significance_authorized'] for d in x['design'].values()))
    def test_fail_closed(self):
        with patch.object(b,'gate',return_value={'scientific_significance_authorized':True}):
            with self.assertRaises(ValueError):b.analyze()
    def test_report(self):
        h=b.render(b.analyze()).decode();self.assertIn('SCIENTIFIC HOLD',h);self.assertIn('Legacy competitive calibration FAIL',h);self.assertIn('not observed p-values',h);self.assertNotIn('<script',h);self.assertNotIn('http://',h)
    def test_repeatable(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'a';c=Path(d)/'c';self.assertEqual(b.run(a),b.run(c));self.assertEqual((a/'manifest.json').read_bytes(),(c/'manifest.json').read_bytes())
    def test_verify_and_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'a';m=b.run(a);h=b.digest((a/'manifest.json').read_bytes());self.assertEqual(b.verify(a,h),m);(a/'results.json').write_text('{}');self.assertRaises(ValueError,b.verify,a,h)
    def test_overwrite(self):
        with tempfile.TemporaryDirectory() as d:self.assertRaises(FileExistsError,b.run,d)
    def test_unexpected_file(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'a';b.run(a);h=b.digest((a/'manifest.json').read_bytes());(a/'extra').touch();self.assertRaises(ValueError,b.verify,a,h)
    def test_manifest_gate(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/'a';m=b.run(a);m['gates']['external_ingestion']='ALLOW';raw=b.canonical(m);(a/'manifest.json').write_bytes(raw);self.assertRaises(ValueError,b.verify,a,b.digest(raw))
if __name__=='__main__':unittest.main()
