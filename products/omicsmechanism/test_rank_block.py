import itertools
import unittest
import rank_block as b
import rank_prototype as old

def dense(values,hits,w):
    hits=set(hits);n=len(values);k=len(hits)
    total=sum(abs(values[i]) if w else 1 for i in hits)
    run=0.;hi=0.;lo=0.
    for i,v in enumerate(values):
        run+=(abs(v) if w else 1)/total if i in hits else -1/(n-k)
        if i==n-1 or v!=values[i+1]:
            hi=max(hi,run);lo=min(lo,run)
    return (0. if abs(hi+lo)<=1e-12 else hi if hi>-lo else lo),max(hi,-lo)

class BlockTests(unittest.TestCase):
    def test_dense_oracle(self):
        for n in range(3,10):
            stats={str(i):n-i//2 for i in range(n)}
            _,v,s,e=b.prepare(stats)
            for k in range(1,n):
                for hits in itertools.combinations(range(n),k):
                    for w in (0,1):
                        x=b.block_es(v,s,e,hits,w);y=dense(v,hits,w)
                        self.assertAlmostEqual(x[0],y[0],places=12)
                        self.assertAlmostEqual(x[1],y[1],places=12)
    def test_invariance(self):
        stats={"A":4,"B":4,"C":2,"D":-1,"E":-1}
        a=b.evaluate(stats,{"x":["A","D"]})
        z=b.evaluate(dict(reversed(list(stats.items()))),{"x":["D","A"]})
        self.assertEqual(a,z)
        x=b.evaluate(stats,{"x":["B","E"]})["rows"][0]
        self.assertEqual(a["rows"][0]["absolute_es"],x["absolute_es"])
        self.assertEqual(a["rows"][0]["p_two_sided"],x["p_two_sided"])
    def test_no_tie_es(self):
        _,v,s,e=b.prepare(dict(zip("ABCDE",[5,3,1,-2,-4])))
        for h in itertools.combinations(range(5),2):
            self.assertAlmostEqual(b.block_es(v,s,e,h)[0],old.es_from_positions(v,h)[0],places=12)
    def test_exact_null_calibration(self):
        stats=dict(zip("ABCDEFGH",[4,4,2,2,1,-1,-3,-3]))
        for k in (2,3,4):
            sets={str(i):list(x) for i,x in enumerate(itertools.combinations(stats,k))}
            rows=b.evaluate(stats,sets,weight=0)["rows"]
            p=[x["p_two_sided"] for x in rows]
            for a in (.01,.05,.1,.2,.5,1):
                self.assertLessEqual(sum(x<=a for x in p)/len(p),a+1e-12)
    def test_ambiguous(self):
        stats=dict(zip("ABCD",[4,3,2,1]))
        x=b.evaluate(stats,{"x":["A","D"]},weight=0)["rows"][0]
        self.assertEqual(x["es"],0)
        self.assertEqual(x["absolute_es"],.5)
        self.assertEqual(x["direction"],"ambiguous")
        self.assertEqual(x["leading_edge"],[])
    def test_zero_weight(self):
        x=b.evaluate({"A":1,"B":0,"C":0,"D":-1},{"x":["A","B"],"y":["A","B","D"]})
        self.assertEqual(x["rows"][0]["reason"],"zero_weight_sets_possible")
        self.assertEqual(x["rows"][1]["status"],"TESTED")
    def test_monte_carlo(self):
        stats={str(i):i//2+1 for i in range(40)}
        sets={"x":[str(i) for i in range(30,40)]}
        a=b.evaluate(stats,sets,permutations=99)
        self.assertEqual(a,b.evaluate(stats,sets,permutations=99))
        self.assertEqual(a["rows"][0]["null_mode"],"monte_carlo")
        self.assertGreaterEqual(a["rows"][0]["p_two_sided"],.01)
    def test_large_finite(self):
        x=b.evaluate({"A":1e308,"B":9e307,"C":-1e308,"D":-9e307},{"x":["A","B"]})
        self.assertEqual(x["rows"][0]["es"],1)
    def test_invalid(self):
        for stats in ({"A":1,"B":1,"C":1},{"A":1,"B":2,"C":float("nan")}):
            with self.assertRaises(ValueError):b.evaluate(stats,{"x":["A","B"]})
        with self.assertRaises(ValueError):b.evaluate({"A":1,"B":2,"C":3},{"x":["A","A"]})
if __name__=="__main__":unittest.main()
