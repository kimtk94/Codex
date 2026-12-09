import unittest, tempfile
from pathlib import Path
from scipy.stats import binom
import design_v9 as v
class V9Tests(unittest.TestCase):
    def test_registry(self):
        ts=v.registry(); p=v.plan(ts)
        self.assertEqual(len(p["include"]),15)
        self.assertEqual(len({i for c in p["include"] for i in c["ids"].split(",")}),75)
    def test_paired(self):
        f=lambda n:v.power_t(n,.5,True,.05)>=.8
        n=v.min_n(f,10000)
        self.assertEqual(n,34);self.assertTrue(f(n));self.assertFalse(f(n-1))
    def test_independent(self):
        f=lambda n:v.power_t(n,.5,False,.05)>=.8
        self.assertEqual(v.min_n(f,10000),64)
    def test_quadrature_convergence(self):
        for n,d,paired in [(34,.5,True),(64,.5,False),(200,.3,True),(10,.8,True),(250,.3,False)]:
            self.assertAlmostEqual(v.power_t(n,d,paired,.05,256),v.power_t(n,d,paired,.05,512),places=5)
    def test_carrier(self):
        f=lambda n:binom.sf(9,n,.01)>=.9
        n=v.min_n(f,lo=10)
        self.assertTrue(f(n));self.assertFalse(f(n-1))
    def test_all_designs(self):
        for s in (s for s in v.registry() if s["kind"]=="design"):
            rows=v.design(s)["rows"]; self.assertEqual(len(rows),6)
            for row in rows:
                if "achieved_power" in row:self.assertGreaterEqual(row["achieved_power"],row["target_power"])
                if "n_per_arm_or_pairs_bonferroni_6" in row:self.assertGreater(row["n_per_arm_or_pairs_bonferroni_6"],row["n_per_arm_or_pairs"])
    def test_hash_gate(self):
        s=next(s for s in v.registry() if s["kind"]=="audit")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"v8"/"collected"/("v8-result-"+s["prior_id"])/"result.json"
            p.parent.mkdir(parents=True);p.write_text("{}")
            with self.assertRaisesRegex(ValueError,"hash mismatch"):v.prior(s,Path(tmp))
    def test_replicate_not_donor(self):
        s={"accession":"GSE1","topic":"as"}
        j={"status":"completed","metrics":{"accession":"GSE1","registered_samples":5,"donor_key_coverage":{"replicate":5},"organism_counts":{"Homo sapiens":5},"condition_key_coverage":{"group":5},"processed_filename_candidates":["count.tsv"],"explicit_restriction_detected":False,"assay_types":["Expression profiling by high throughput sequencing"],"title":"test","sha256":"a"*64}}
        m,status=v.audit(s,j,False)
        self.assertEqual(status,"completed");self.assertEqual(m["explicit_donor_field_max"],0);self.assertFalse(m["quantitative_access_authorized"]);self.assertTrue(any("not direct serum protein" in x for x in m["blockers"]))
    def test_local_retry_hold(self):
        m,status=v.audit({"accession":"GSE1"},{"status":"blocked"},False)
        self.assertEqual(status,"blocked");self.assertFalse(m["quantitative_access_authorized"])
if __name__=="__main__":unittest.main()