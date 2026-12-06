import itertools
import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import engine

HEADER = "gene_id\tlog2fc\tstatistic\tpvalue\tpadj\n"
RAW = (HEADER + "A\t2\t4\t0.001\t0.01\nB\t-1\t-3\t0.002\t0.02\nC\t0\t0\t1\t1\nD\t1\t1\t0.4\t0.5\n").encode()
META = dict(species="Homo sapiens", id_namespace="HGNC_symbol", numerator="treated", denominator="control",
            contrast_definition="numerator_minus_denominator", statistic_type="wald_z", complete_tested_universe=True, tested_gene_ids=list("ABCD"))
SETS = dict(data_class="synthetic", species="Homo sapiens", id_namespace="HGNC_symbol", version="fixture-v1", gene_sets={"AB": ["A","B"], "CD": ["C","D"], "outside": ["Z"]})

class TestEngine(unittest.TestCase):
    def test_positive(self):
        self.assertEqual(set(engine.load_genes(RAW, META)), set("ABCD"))

    def test_invalid_input(self):
        for raw in (RAW.replace(b"2\t4", b"nan\t4"), RAW.replace(b"0.01", b"1.1"), RAW + RAW.splitlines(keepends=True)[1], RAW.replace(b"D\t", b"X\t"), RAW.replace(b"\t0.5", b"")):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                engine.load_genes(raw, META)

    def test_invalid_metadata(self):
        for patch in ({"species":"mouse"}, {"id_namespace":"unknown"}, {"denominator":"treated"}, {"contrast_definition":"unknown"}, {"complete_tested_universe":False}, {"tested_gene_ids":["A","A","B","C","D"]}, {"tested_gene_ids":["A","B"]}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                engine.load_genes(RAW, {**META, **patch})

    def test_license_gate(self):
        with self.assertRaises(ValueError):
            engine.load_sets({**SETS, "data_class":"external"}, META)
        with self.assertRaises(ValueError):
            engine.load_sets({**SETS, "id_namespace":"Ensembl_gene"}, META)
        with self.assertRaises(ValueError):
            engine.load_sets({**SETS, "gene_sets":{"bad":["A","A"]}}, META)

    def test_signed_contract(self):
        for raw in (RAW.replace(b"2\t4", b"2\t-4"), RAW.replace(b"2\t4", b"2\t0"), RAW.replace(b"0\t0", b"0\t1")):
            with self.assertRaises(ValueError):
                engine.load_genes(raw, META)
        for kind in (None, "unsigned_f", "chi_squared", "unknown"):
            with self.assertRaises(ValueError):
                engine.load_genes(RAW, {**META, "statistic_type": kind})

    def test_pinned_source(self):
        self.assertTrue(engine.load_sets(SETS, META))
        for changed in ({**SETS, "version":"unverified"},
                        {**SETS, "gene_sets":{**SETS["gene_sets"], "AB":["A","C"]}},
                        {**SETS, "source":"external"}):
            with self.assertRaises(ValueError):
                engine.load_sets(changed, META)

    def test_extreme_tail_and_bh(self):
        logp = engine.hypergeom_log_tail(20000,1000,1000,1000)
        expected = -math.log(math.comb(20000,1000))
        self.assertAlmostEqual(logp, expected, places=8)
        self.assertEqual(math.exp(logp), 0.0)
        self.assertAlmostEqual(engine.bh_log([logp, math.log(.1)])[0], logp+math.log(2), places=10)
        genes={f"G{i}":{"padj":.01 if i<300 else 1., "log2fc":1.} for i in range(2000)}
        rows=engine.ora(genes, {"extreme":set(f"G{i}" for i in range(300))})
        self.assertTrue(rows[0]["pvalue_underflow"])
        self.assertTrue(rows[0]["padj_underflow"])
        self.assertTrue(math.isfinite(rows[0]["log_pvalue"]))
        self.assertTrue(rows[0]["log_padj"] >= rows[0]["log_pvalue"])

    def test_hypergeom_exhaustive(self):
        for N in range(1,9):
            for K in range(N+1):
                for n in range(N+1):
                    draws = list(itertools.combinations(range(N), n))
                    for k in range(min(K,n)+1):
                        exact = sum(sum(x<K for x in d)>=k for d in draws)/len(draws)
                        self.assertAlmostEqual(engine.hypergeom_tail(N,K,n,k), exact, places=14)

    def test_bh(self):
        for actual, expected in zip(engine.bh([.01,.04,.03,.002]), [.02,.04,.04,.008]):
            self.assertAlmostEqual(actual, expected)

    def test_ora(self):
        rows=engine.ora(engine.load_genes(RAW,META),engine.load_sets(SETS,META))
        self.assertEqual(len(rows),9)
        by={(x["direction"],x["pathway"]):x for x in rows}
        self.assertAlmostEqual(by["all","AB"]["pvalue"],1/6)
        self.assertEqual(by["all","CD"]["pvalue"],1)
        self.assertEqual(by["up","AB"]["hit_ids"],["A"])
        self.assertEqual(by["down","AB"]["hit_ids"],["B"])
        self.assertEqual(by["all","outside"]["unmapped_members"],1)
        self.assertEqual(by["all","outside"]["pvalue"],1)
        self.assertTrue(all(r["padj"]>=r["pvalue"]-1e-14 for r in rows))

    def test_duplicate_json(self):
        with self.assertRaises(ValueError):
            engine.json_object(b'{"x":1,"x":2}')

    def test_cli_reproducibility_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            (p/"genes.tsv").write_bytes(RAW)
            (p/"meta.json").write_text(json.dumps(META))
            (p/"sets.json").write_text(json.dumps(SETS))
            base=[sys.executable,str(Path(engine.__file__).resolve()),"--genes",str(p/"genes.tsv"),"--metadata",str(p/"meta.json"),"--gene-sets",str(p/"sets.json"),"--output"]
            for name in ("one","two"):
                subprocess.run(base+[str(p/name)],check=True,capture_output=True)
            for name in ("results.json","results.tsv","manifest.json"):
                self.assertEqual((p/"one"/name).read_bytes(),(p/"two"/name).read_bytes())
            manifest=json.loads((p/"one"/"manifest.json").read_text())
            self.assertEqual(manifest["gene_set_canonical_sha256"], engine.APPROVED_SYNTHETIC["fixture-v1"])
            self.assertEqual(manifest["statistic_type"], "wald_z")
            for name,digest in manifest["output_sha256"].items():
                self.assertEqual(engine.sha((p/"one"/name).read_bytes()),digest)
            self.assertNotEqual(subprocess.run(base+[str(p/"one")],capture_output=True).returncode,0)
            (p/"genes.tsv").write_bytes(RAW.replace(b"0.01",b"nan"))
            self.assertEqual(subprocess.run(base+[str(p/"bad")],capture_output=True).returncode,2)
            self.assertFalse((p/"bad").exists())

if __name__ == "__main__":
    unittest.main()
