import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import engine
import synthetic_pipeline as p

class PipelineTests(unittest.TestCase):
    def test_reproducibility_and_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b"
            m=p.run(a);n=p.run(b)
            self.assertEqual(m,n)
            self.assertEqual(set(x.name for x in a.iterdir()),set(m["output_sha256"])|{"manifest.json"})
            for name,digest in m["output_sha256"].items():
                self.assertEqual((a/name).read_bytes(),(b/name).read_bytes())
                self.assertEqual(engine.sha((a/name).read_bytes()),digest)
            self.assertEqual((a/"manifest.json").read_bytes(),(b/"manifest.json").read_bytes())
            self.assertFalse(m["external_ingestion"])
            self.assertEqual(m["row_counts"],{"ora":9,"legacy_prerank":3,"tie_block":3,"signed_regulator":4})
    def test_reversal(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b";p.run(a);p.run(b,"reversed")
            x,y=[json.loads((v/"results.json").read_text()) for v in (a,b)]
            for method,field in (("tie_block","es"),("signed_regulator","raw_signed_mean")):
                for u,v in zip(x[method]["rows"],y[method]["rows"]):
                    if u[field] is None: self.assertIsNone(v[field])
                    else:
                        self.assertAlmostEqual(u[field],-v[field])
                        self.assertAlmostEqual(u["p_two_sided"],v["p_two_sided"])
            def hits(z,direction):return {r["pathway"]:r["hit_ids"] for r in z["ora"]["rows"] if r["direction"]==direction}
            self.assertEqual(hits(x,"up"),hits(y,"down"))
    def test_ties_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"a";m=p.run(a,"ties");x=json.loads((a/"results.json").read_text())
            self.assertEqual(x["legacy_prerank"]["reason"],"tied_ranks")
            self.assertNotIn("legacy_prerank.tsv",m["output_sha256"])
            self.assertEqual(x["tie_block"]["tied_genes"],4)
            self.assertEqual(x["signed_regulator"]["rows"][-1]["status"],"NOT_TESTED")
            self.assertEqual(x["tie_block"]["rows"][-1]["status"],"NOT_TESTED")
    def test_cli_denies_external_and_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"a";cmd=[sys.executable,str(Path(p.__file__).resolve()),"--output",str(a)]
            self.assertEqual(subprocess.run(cmd+["--genes","external.tsv"],capture_output=True).returncode,2)
            self.assertFalse(a.exists())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            digest=engine.sha((a/"manifest.json").read_bytes())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
            self.assertEqual(engine.sha((a/"manifest.json").read_bytes()),digest)
    def test_bad_scenario(self):
        with tempfile.TemporaryDirectory() as d:
            a=Path(d)/"a"
            with self.assertRaises(ValueError):p.run(a,"external")
            self.assertFalse(a.exists())
if __name__=="__main__":unittest.main()
