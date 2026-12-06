import unittest
import benchmark_metrics as b
U=["A","B","C","D","E","F"]
class MetricsTests(unittest.TestCase):
    def test_perfect(self):
        x=b.score_case("A",-1,U,{"A":-9,"B":2})
        self.assertEqual((x["mrr"],x["top1"],x["direction_correct"]),(1,1,1))
    def test_tie(self):
        x=b.score_case("B",1,U,{"A":3,"B":3,"C":-3,"D":1})
        self.assertAlmostEqual(x["mrr"],(1+1/2+1/3)/3)
        self.assertAlmostEqual(x["top1"],1/3)
        self.assertEqual(x["top5"],1)
    def test_missing_wrong_direction(self):
        self.assertEqual(b.score_case("A",1,U,{"B":3})["mrr"],0)
        self.assertEqual(b.score_case("A",1,U,{"A":-3})["direction_correct"],0)
        self.assertEqual(b.score_case("A",1,U,{"A":0})["direction_correct"],0)
    def test_invalid(self):
        for scores in ({"Z":1},{"A":float("nan")},{"A":True}):
            with self.assertRaises(ValueError): b.score_case("A",1,U,scores)
        with self.assertRaises(ValueError): b.score_case("A",True,U,{"A":1})
    def test_study_macro(self):
        rows=[dict(study=s,contrast=str(i),target="A",expected_sign=1,universe=U,scores=x)
              for i,(s,x) in enumerate([("X",{"A":2}),("X",{"A":2}),("Y",{})])]
        x=b.macro_summary(rows)
        self.assertEqual(x["study_macro"]["mrr"],.5)
        self.assertEqual(x["covered_contrasts"],2)
        self.assertEqual(x["direction_among_covered"],1)
        with self.assertRaises(ValueError): b.macro_summary(rows+[rows[0]])
    def test_null_missing(self):
        rows=[dict(study="X",contrast=str(i),universe=["A","B"],qvalues=q)
              for i,q in enumerate([{"A":.01,"B":.9},{"A":.6,"B":.8},None])]
        x=b.null_summary(rows)
        self.assertEqual((x["evaluated"],x["missing"],x["rate"]),(2,1,.5))
        with self.assertRaises(ValueError): b.null_summary([{**rows[0],"qvalues":{"A":.9}}])
    def test_split_leakage(self):
        a=[dict(study="X",sample_ids=["s1"],control_pool_ids=["c1"])]
        z=dict(study="Y",sample_ids=["s2"],control_pool_ids=["c2"])
        self.assertTrue(b.check_split(a,[z]))
        for patch in ({"study":"X"},{"sample_ids":["s1"]},{"control_pool_ids":["c1"]}):
            with self.assertRaises(ValueError): b.check_split(a,[{**z,**patch}])
if __name__=="__main__": unittest.main()
