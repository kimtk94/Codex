import unittest
import paired_benchmark as p
U=["A","B","C","D"]
M=["product","baseline"]
def case(study,contrast="1",product=None,baseline=None):
    return dict(study=study,contrast=contrast,target="A",expected_sign=-1,universe=U,
        scores_by_method={"product":{"A":-3} if product is None else product,
        "baseline":{"A":-1,"B":3} if baseline is None else baseline})
class PairedTests(unittest.TestCase):
    def run_cases(self,rows): return p.paired_mrr(rows,U,M,"product","baseline",draws=1000)
    def test_known_delta(self):
        x=self.run_cases([case("s1"),case("s2")])
        self.assertEqual(x["study_macro_delta_mrr"],.5)
        self.assertEqual(x["bootstrap_percentile_ci95"],[.5,.5])
        self.assertAlmostEqual(x["random_expected_mrr"],(1+.5+1/3+.25)/4)
        self.assertEqual(x["uncertainty_status"],"DESCRIPTIVE_ONLY_SMALL_N")
    def test_macro_not_micro_and_failure(self):
        rows=[case("s1","1"),case("s1","2"),case("s2",product={})]
        x=self.run_cases(rows)
        self.assertEqual(x["study_macro_delta_mrr"],0)
        self.assertEqual(x["methods"]["product"]["covered"],.5)
        self.assertEqual(x,self.run_cases(rows))
    def test_mismatch(self):
        r=case("s1")
        for change in (dict(universe=["A","B"]),dict(scores_by_method={"product":{}})):
            with self.assertRaises(ValueError): self.run_cases([{**r,**change}])
        with self.assertRaises(ValueError): self.run_cases([r,r])
    def test_one_study(self):
        self.assertIsNone(self.run_cases([case("s1")])["bootstrap_percentile_ci95"])
    def test_null(self):
        rows=[dict(study="s",contrast=str(i),universe=U,qvalues=None if i==0 else {x:.9 for x in U}) for i in range(30)]
        x=p.evaluate_null(rows)
        self.assertEqual(x["status"],"INSUFFICIENT")
        self.assertEqual(x["evaluated"],29)
        self.assertGreater(x["wilson95"][1],0)
    def test_null_complete(self):
        rows=[dict(study=str(i),contrast="1",universe=U,qvalues={x:.9 for x in U}) for i in range(30)]
        self.assertEqual(p.evaluate_null(rows)["status"],"DESCRIPTIVE")
if __name__=="__main__": unittest.main()
