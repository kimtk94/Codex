"""Synthetic unit tests for the real-data workflow (no GEO data needed)."""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import datasets, de, idmap, mechanism  # noqa: E402


class TestBH(unittest.TestCase):
    def test_matches_statsmodels(self):
        from statsmodels.stats.multitest import multipletests
        p = np.random.default_rng(1).uniform(size=500) ** 3
        np.testing.assert_allclose(de.bh(p), multipletests(p, method="fdr_bh")[1], rtol=0, atol=1e-12)


class TestIdMap(unittest.TestCase):
    def setUp(self):
        self.h = pd.DataFrame({"symbol": ["AAA", "BBB", "CCC"], "status": ["Approved"] * 3,
                               "ensembl_gene_id": ["ENSG1", "ENSG2", None], "entrez_id": ["1", "2", "3"],
                               "prev_symbol": ["OLD1", "OLDX", "OLDX|BBB"]})

    def test_previous_symbol_only_if_unambiguous(self):
        m = idmap.mapper(self.h, "HGNC_symbol")
        self.assertEqual(m["OLD1"], "AAA")
        self.assertNotIn("OLDX", m)          # maps to two approved symbols
        self.assertEqual(m["BBB"], "BBB")     # approved symbol wins over a previous symbol

    def test_collapse_keeps_highest_expression_and_reports_loss(self):
        d = pd.DataFrame({"gene_id": ["1", "2", "9"], "log2fc": [1, 2, 3], "statistic": [1, 2, 3],
                          "pvalue": [.1, .2, .3], "padj": [.1, .2, .3], "baseMean": [5, 50, 1]})
        out, info = idmap.to_symbols(d, self.h, "Entrez_gene")
        self.assertEqual(info, dict(input=3, unmapped=1, collapsed_duplicates=0, output=2))
        self.assertEqual(list(out["gene_id"]), ["BBB", "AAA"])


class TestULM(unittest.TestCase):
    def test_recovers_planted_regulator_and_sign(self):
        rng = np.random.default_rng(3)
        genes = [f"G{i}" for i in range(2000)]
        stat = pd.Series(rng.normal(size=2000), index=genes)
        act, rep = genes[:40], genes[40:80]
        stat[act] += 3
        stat[rep] -= 3
        net = pd.DataFrame({"source": ["TF_UP"] * 40 + ["TF_DOWN"] * 40 + ["TF_NULL"] * 40,
                            "target": act + act + genes[500:540],
                            "weight": [1.0] * 40 + [-1.0] * 40 + [1.0] * 40})
        r = mechanism.ulm(stat, net).set_index("source")
        self.assertGreater(r.loc["TF_UP", "score"], 10)
        self.assertLess(r.loc["TF_DOWN", "score"], -10)
        self.assertGreater(r.loc["TF_NULL", "pvalue"], 0.01)

    def test_min_targets(self):
        stat = pd.Series([1.0, 2.0, 3.0], index=["A", "B", "C"])
        net = pd.DataFrame({"source": ["T"] * 2, "target": ["A", "B"], "weight": [1.0, 1.0]})
        with self.assertRaises(KeyError):
            mechanism.ulm(stat, net)  # no regulator has >=5 targets -> empty result


class TestEngineContract(unittest.TestCase):
    def test_engine_rejects_sign_mismatch(self):
        d = pd.DataFrame({"gene_id": ["A", "B"], "log2fc": [1.0, -1.0], "statistic": [2.0, 2.0],
                          "pvalue": [.01, .01], "padj": [.02, .02]})
        with self.assertRaises(ValueError):
            mechanism.engine_ora(d, {"S": ["A"]})

    def test_engine_ora_runs_on_valid_table(self):
        d = pd.DataFrame({"gene_id": [f"G{i}" for i in range(50)], "log2fc": [2.0] * 10 + [0.1] * 40,
                          "statistic": [5.0] * 10 + [0.2] * 40, "pvalue": [1e-6] * 10 + [.8] * 40,
                          "padj": [1e-5] * 10 + [.9] * 40})
        r = mechanism.engine_ora(d, {"HIT": [f"G{i}" for i in range(8)], "MISS": [f"G{i}" for i in range(30, 40)]})
        up = r[r["direction"] == "up"].set_index("pathway")
        self.assertEqual(up.loc["HIT", "overlap"], 8)
        self.assertLess(up.loc["HIT", "padj"], up.loc["MISS", "padj"])


class TestDESeq(unittest.TestCase):
    def test_detects_planted_fold_change_and_orientation(self):
        rng = np.random.default_rng(5)
        n_g, mu = 300, rng.uniform(50, 500, 300)
        counts = pd.DataFrame(rng.negative_binomial(10, 10 / (10 + np.outer(mu, np.ones(8)))),
                              index=[f"G{i}" for i in range(n_g)], columns=[f"S{i}" for i in range(8)])
        counts.iloc[:20, 4:] = rng.negative_binomial(10, 10 / (10 + mu[:20, None] * 4 * np.ones((1, 4))))
        meta = pd.DataFrame({"condition": ["ctl"] * 4 + ["trt"] * 4}, index=counts.columns)
        spec = dict(id="t", factor="condition", numerator="trt", denominator="ctl", covariates=[])
        res, norm, m, info = de.run_deseq(counts, meta, spec)
        top = set(res.sort_values("pvalue")["gene_id"].head(20))
        self.assertGreaterEqual(len(top & {f"G{i}" for i in range(20)}), 17)
        self.assertGreater(res.set_index("gene_id").loc[[f"G{i}" for i in range(20)], "log2fc"].median(), 1.5)
        self.assertTrue((np.sign(res["log2fc"]) == np.sign(res["statistic"])).all())

    def test_requires_two_samples_per_group(self):
        counts = pd.DataFrame(np.ones((5, 3), int) * 20, columns=["a", "b", "c"], index=list("VWXYZ"))
        meta = pd.DataFrame({"condition": ["ctl", "ctl", "trt"]}, index=counts.columns)
        with self.assertRaises(ValueError):
            de.run_deseq(counts, meta, dict(id="t", factor="condition", numerator="trt", denominator="ctl"))


class TestDETableTier(unittest.TestCase):
    def _table(self, n=6000):
        rng = np.random.default_rng(0)
        lfc = rng.normal(size=n)
        p = rng.uniform(size=n)
        return pd.DataFrame({"gene_id": [f"G{i}" for i in range(n)], "log2fc": lfc, "statistic": lfc * 3,
                             "pvalue": p, "padj": np.minimum(p * 2, 1)})

    META = dict(species="Homo sapiens", statistic_type="wald_z", complete_tested_universe=True,
                numerator="a", denominator="b", id_namespace="HGNC_symbol")

    def test_accepts_complete_table(self):
        import de_table_tier
        errors, _ = de_table_tier.validate(self._table(), self.META)
        self.assertEqual(errors, [])

    def test_rejects_filtered_list_sign_mismatch_and_species(self):
        import de_table_tier
        t = self._table()
        t.loc[0, "statistic"] = -t.loc[0, "statistic"]
        errors, _ = de_table_tier.validate(t.head(300), dict(self.META, species="Mus musculus"))
        text = " ".join(errors)
        for needle in ("Homo sapiens", "signs disagree", "complete tested universe"):
            self.assertIn(needle, text)


class TestMCP(unittest.TestCase):
    def test_scores_are_marker_means_and_skip_low_coverage(self):
        import deconvolution
        expr = pd.DataFrame([[1, 3], [3, 5], [5, 7], [9, 9]], index=["A", "B", "C", "D"], columns=["s1", "s2"], dtype=float)
        sc, cover = deconvolution.mcp_scores(expr, {"Pop": ["A", "B", "C", "X"], "Low": ["D", "Y", "Z"]})
        self.assertEqual(list(sc.index), ["Pop"])
        self.assertEqual(list(sc.loc["Pop"]), [3.0, 5.0])
        self.assertEqual(cover, {"Pop": "3/4", "Low": "1/3"})


class TestRawTier(unittest.TestCase):
    def test_lane_and_transcript_summing_and_reference_comparison(self):
        import gzip
        import raw_tier
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            fa = t / "tx.fa.gz"
            with gzip.open(fa, "wt") as fh:
                fh.write(">ENST1|ENSG1|-|-|A-201|GENEA|100|protein_coding|\nACGT\n")
                fh.write(">ENST2|ENSG1|-|-|A-202|GENEA|100|protein_coding|\nACGT\n")
                fh.write(">ENST3|ENSG2|-|-|B-201|GENEB|100|lncRNA|\nACGT\n")
            for name, rows in (("r1", [("ENST1", 10.4), ("ENST2", 5.0), ("ENST3", 1.0)]),
                               ("r2", [("ENST1", 4.0), ("ENST2", 0.0), ("ENST3", 2.2)])):
                (t / f"{name}.sf").write_text("Name\tNumReads\n" + "".join(f"{a}\t{b}\n" for a, b in rows))
            counts, unmapped = raw_tier.gene_counts({"S1": [t / "r1.sf", t / "r2.sf"]}, raw_tier.tx2gene_from_gencode(fa))
            self.assertEqual(counts.loc["GENEA", "S1"], 19)   # 10.4 + 5 + 4 = 19.4 -> 19
            self.assertEqual(counts.loc["GENEB", "S1"], 3)    # 1 + 2.2 = 3.2 -> 3
            self.assertEqual(unmapped, 0)
            ref = pd.DataFrame({"S1": [20, 3]}, index=["GENEA", "GENEB"])
            cmp, shared = raw_tier.compare_to_reference(counts, ref, min_count=0)
            self.assertEqual(shared, 2)
            self.assertAlmostEqual(cmp.loc[0, "spearman"], 1.0)

    def test_run_grouping(self):
        import raw_tier
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "ena.tsv"
            p.write_text("run_accession\tsample_title\tfastq_ftp\tfastq_bytes\nR2\tS_a\tx\t1\nR1\tS_a\tx\t1\nR1\tS_a\tx\t1\nR3\tT_b\tx\t1\n")
            groups, _ = raw_tier.runs_by_sample(p, "^S_")
            self.assertEqual(groups, {"S_a": ["R1", "R2"]})


class TestCustomerInput(unittest.TestCase):
    def _inputs(self):
        rng = np.random.default_rng(2)
        genes = [f"ENSG{i:011d}.{i % 3 + 1}" for i in range(12000)]
        counts = pd.DataFrame(rng.poisson(50, (12000, 6)), columns=[f"s{i}" for i in range(6)])
        counts.insert(0, "gene_id", genes)
        samples = pd.DataFrame({"sample_id": [f"s{i}" for i in range(6)], "condition": ["A"] * 3 + ["B"] * 3})
        project = {"species": "Homo sapiens", "contrasts": [{"id": "B_vs_A", "factor": "condition", "numerator": "B", "denominator": "A"}]}
        return counts, samples, project

    def test_detects_namespace_and_strips_versions(self):
        import customer_run
        counts, samples, project = self._inputs()
        c, m, ns, warns = customer_run.validate(counts, samples, project)
        self.assertEqual(ns, "Ensembl_gene")
        self.assertTrue(c.index[0].startswith("ENSG") and "." not in c.index[0])
        self.assertEqual(customer_run.detect_namespace(["7157", "672", "1956"]), "Entrez_gene")
        self.assertEqual(customer_run.detect_namespace(["TP53", "BRCA1", "EGFR"]), "HGNC_symbol")

    def test_rejects_normalized_values_missing_samples_and_small_groups(self):
        import customer_run
        counts, samples, project = self._inputs()
        bad = counts.copy()
        bad["s0"] = bad["s0"] * 1.5 + 0.1
        with self.assertRaisesRegex(customer_run.InputError, "raw integers"):
            customer_run.validate(bad, samples, project)
        with self.assertRaisesRegex(customer_run.InputError, "missing from the count table"):
            customer_run.validate(counts.drop(columns=["s5"]), samples, project)
        small = samples.assign(condition=["A"] * 5 + ["B"])
        with self.assertRaisesRegex(customer_run.InputError, "need >= 2"):
            customer_run.validate(counts, small, project)
        with self.assertRaisesRegex(customer_run.InputError, "Homo sapiens"):
            customer_run.validate(counts, samples, dict(project, species="Mus musculus"))


class TestChecksums(unittest.TestCase):
    def test_rejects_modified_raw_file(self):
        with tempfile.TemporaryDirectory() as t:
            rel = "GSE152418/GSE152418_series_matrix.txt.gz"
            (Path(t) / "GSE152418").mkdir()
            (Path(t) / rel).write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                datasets.verified_bytes(t, rel)


if __name__ == "__main__":
    unittest.main()
