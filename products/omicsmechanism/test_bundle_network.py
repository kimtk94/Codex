import tempfile
import unittest
from pathlib import Path
import json
import engine
import synthetic_pipeline as p
import bundle_verify as v
import synthetic_network as g

class BundleTests(unittest.TestCase):
    def test_verified(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"run";p.run(a)
            h=v.digest((a/"manifest.json").read_bytes())
            m,files=v.verify(a,h)
            self.assertEqual(len(files),9)
            self.assertEqual(m["scenario"],"base")
    def test_tamper_and_extra(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"run";p.run(a);h=v.digest((a/"manifest.json").read_bytes())
            f=a/"results.json";raw=f.read_bytes();f.write_bytes(raw+b" ")
            with self.assertRaises(ValueError):v.verify(a,h)
            f.write_bytes(raw);(a/"extra").write_text("x")
            with self.assertRaises(ValueError):v.verify(a,h)
    def test_missing_and_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"run";p.run(a);h=v.digest((a/"manifest.json").read_bytes())
            (a/"genes.tsv").unlink()
            with self.assertRaises(ValueError):v.verify(a,h)
            with self.assertRaises(ValueError):v.verify(a,"0"*64)
    def test_forged_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"run";p.run(a);h=v.digest((a/"manifest.json").read_bytes())
            m=json.loads((a/"manifest.json").read_bytes());m["external_ingestion"]=True
            (a/"manifest.json").write_text(json.dumps(m))
            with self.assertRaises(ValueError):v.verify(a,h)
            with self.assertRaises(ValueError):v.verify(a,v.digest((a/"manifest.json").read_bytes()))
    def test_pinned_network(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"run";p.run(a)
            # Prior evidence is pinned to the recorded Python version; cross-version bytes may differ.
            from unittest.mock import patch
            with patch.object(v,"pinned_hash",return_value=v.digest((a/"manifest.json").read_bytes())):
                z=g.build(a,"base")
                self.assertEqual((len(z["nodes"]),len(z["edges"])),(14,12))
                self.assertEqual(sum(e["agreement"]=="NOT_EVALUABLE" for e in z["edges"]),2)
                self.assertTrue(all(not e["causal_claim"] and not e["literature_refs"] for e in z["edges"]))
                self.assertTrue(all(e["source_sha256"] for e in z["edges"]))
                with self.assertRaises(ValueError):g.build(a,"ties")
if __name__=="__main__":unittest.main()
