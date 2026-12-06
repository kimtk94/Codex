import itertools
import math
import random
import unittest
import rank_prototype as r

def dense(values,hits,weight):
    hits=set(hits);k=len(hits);n=len(values)
    total=sum(abs(values[i]) if weight else 1 for i in hits)
    run=0.;hi=0.;lo=0.
    for i,v in enumerate(values):
        run+=(abs(v) if weight else 1)/total if i in hits else -1/(n-k)
        hi=max(hi,run);lo=min(lo,run)
    return 0. if abs(hi-abs(lo))<=1e-12 else hi if hi>abs(lo) else lo

class RankTests(unittest.TestCase):
    def test_sparse_oracle(self):
        for n in range(3,10):
            values=list(range(n,0,-1))
            for k in range(1,n):
                for hits in itertools.combinations(range(n),k):
                    for w in (0,1):
                        self.assertAlmostEqual(r.es_from_positions(values,hits,w)[0],dense(values,hits,w),places=12)
    def test_direction_edges(self):
        stats=dict(zip("ABCDEF",[6,4,2,-1,-3,-5]))
        rows=r.prerank(stats,{"top":["A","B"],"bottom":["E","F"]})["rows"]
        self.assertAlmostEqual(rows[0]["es"],-1)
        self.assertEqual(rows[0]["leading_edge"],["E","F"])
        self.assertAlmostEqual(rows[1]["es"],1)
        self.assertEqual(rows[1]["leading_edge"],["A","B"])
        self.assertEqual(rows[0]["null_mode"],"exact")
        self.assertTrue(all(0<x["pvalue"]<=1 and x["bh_q"]>=x["pvalue"] for x in rows))
    def test_exact_p_oracle(self):
        stats=dict(zip("ABCDE",[5,3,1,-2,-4]))
        result=r.prerank(stats,{"A":["A","B"]},weight=0)["rows"][0]
        null=[dense(list(stats.values()),h,0) for h in itertools.combinations(range(5),2)]
        same=[x for x in null if x>0]
        self.assertAlmostEqual(result["pvalue"],sum(x>=1-1e-12 for x in same)/len(same))
    def test_monte_carlo(self):
        stats={f"G{i}":i+1 for i in range(40)}
        a=r.prerank(stats,{"x":[f"G{i}" for i in range(30,40)]},permutations=99)
        self.assertEqual(a,r.prerank(dict(reversed(list(stats.items()))),{"x":[f"G{i}" for i in range(39,29,-1)]},permutations=99))
        row=a["rows"][0]
        self.assertEqual(row["null_mode"],"monte_carlo")
        self.assertGreater(row["pvalue"],0)
    def test_filters(self):
        stats=dict(zip("ABCDEF",[6,4,2,-1,-3,-5]))
        a=r.prerank(stats,{"full":list(stats),"missing":["A","X","Y","Z"],"ok":["A","B"]})
        self.assertEqual(a["tested_family_size"],1)
        self.assertIsNone(a["rows"][0]["pvalue"])
        self.assertIsNone(a["rows"][1]["pvalue"])
    def test_invalid(self):
        for stats in ({"A":1,"B":1,"C":2},{"A":1,"B":2,"C":float("nan")},{"A":True,"B":2,"C":3}):
            with self.assertRaises(ValueError):r.prerank(stats,{"x":["A","B"]})
        with self.assertRaises(ValueError):r.prerank({"A":1,"B":2,"C":3},{"x":["A","A"]})
    def test_signed(self):
        a=r.signed_mean({"A":4,"B":-3,"C":1,"TF":99},{"TF":[("A",1),("B",-1),("TF",1)],"TF2":[("A",-1),("B",1)],"low":[("A",1),("X",1),("Y",-1)]})
        by={x["regulator"]:x for x in a["rows"]}
        self.assertEqual(by["TF"]["score"],3.5)
        self.assertEqual(by["TF"]["self_targets_excluded"],1)
        self.assertEqual(by["TF2"]["score"],-3.5)
        self.assertIsNone(by["low"]["score"])
    def test_signed_invalid(self):
        for edges in ([("A",1),("A",-1)],[("A",True)],[("A",0)]):
            with self.assertRaises(ValueError):r.signed_mean({"A":1,"B":2,"C":3},{"TF":edges})
if __name__=="__main__":unittest.main()
