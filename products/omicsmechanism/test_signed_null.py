import itertools
import math
import unittest
import signed_null as s

class SignedNullTests(unittest.TestCase):
    def test_exact_oracle(self):
        stats=dict(zip("ABCDE",[7,4,1,-2,-5]))
        for pos,neg in [(1,1),(2,1),(0,2),(2,0)]:
            n=pos+neg
            assignments=list(itertools.permutations(stats,n))
            scores=[sum(stats[g] for g in x[:pos])-sum(stats[g] for g in x[pos:]) for x in assignments]
            center=sum(scores)/len(scores)
            for genes in assignments:
                edges=[(g,1 if i<pos else -1) for i,g in enumerate(genes)]
                obs=sum(stats[g]*v for g,v in edges)
                p=sum(abs(x-center)>=abs(obs-center)-1e-10 for x in scores)/len(scores)
                row=s.evaluate(stats,{"R":edges})["rows"][0]
                self.assertAlmostEqual(row["p_two_sided"],p,places=12)
    def test_centering(self):
        row=s.evaluate({"A":8,"B":6,"C":4,"D":2},{"R":[("C",1),("D",1)]})["rows"][0]
        self.assertEqual(row["raw_signed_mean"],3)
        self.assertEqual(row["null_expected_mean"],5)
        self.assertEqual(row["direction"],"negative")
    def test_exclusion(self):
        row=s.evaluate({"R":999,"A":4,"B":-4,"C":1,"D":0,"TF":888},
          {"R":[("R",1),("TF",1),("A",1),("B",-1),("X",1)]},excluded_genes=["TF"])["rows"][0]
        self.assertEqual((row["excluded_edges"],row["null_universe_size"],row["mapped_targets"]),(2,4,2))
        self.assertAlmostEqual(row["coverage"],2/3)
    def test_ties_and_order(self):
        stats={"A":3,"B":3,"C":-2,"D":-2}
        edges=[("A",1),("C",-1)]
        self.assertEqual(s.evaluate(stats,{"R":edges}),s.evaluate(dict(reversed(list(stats.items()))),{"R":edges[::-1]}))
    def test_mc(self):
        stats={str(i):i for i in range(50)}
        regulons={"R":[(str(i),1 if i%2 else -1) for i in range(12)]}
        x=s.evaluate(stats,regulons,permutations=99)
        self.assertEqual(x,s.evaluate(stats,regulons,permutations=99))
        self.assertEqual(x["rows"][0]["null_mode"],"monte_carlo")
        self.assertGreaterEqual(x["rows"][0]["p_two_sided"],.01)
    def test_multiple(self):
        rows=s.evaluate({"A":4,"B":2,"C":-2,"D":-4},{"R":[("A",1),("D",-1)],"S":[("B",1),("C",-1)],"X":[("A",1),("Y",1),("Z",1)]})["rows"]
        self.assertEqual(rows[2]["status"],"NOT_TESTED")
        for row in rows[:2]:
            self.assertGreaterEqual(row["bh_q"],row["p_two_sided"])
            self.assertAlmostEqual(row["by_q"],min(1,1.5*row["bh_q"]))
    def test_degenerate(self):
        self.assertEqual(s.evaluate({"A":1,"B":1,"C":1},{"R":[("A",1),("B",-1)]})["rows"][0]["reason"],"constant_null_universe")
        self.assertEqual(s.evaluate({"A":1,"B":2,"C":3},{"R":[("A",1),("B",1),("C",1)]})["rows"][0]["reason"],"degenerate_assignment_space")
    def test_invalid(self):
        for e in ([("A",1),("A",-1)],[("A",True)],[("A",0)]):
            with self.assertRaises(ValueError):s.evaluate({"A":1,"B":2,"C":3},{"R":e})
        with self.assertRaises(ValueError):s.evaluate({"A":1,"B":float("nan"),"C":3},{"R":[("A",1),("B",-1)]})
    def test_large(self):
        row=s.evaluate({"A":1e308,"B":-1e308,"C":1e307},{"R":[("A",1),("B",-1)]})["rows"][0]
        self.assertTrue(math.isfinite(row["raw_signed_mean"]))
        self.assertEqual(row["raw_signed_mean"],1e308)
if __name__=="__main__":unittest.main()
