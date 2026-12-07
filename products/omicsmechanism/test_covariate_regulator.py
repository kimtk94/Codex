import itertools, unittest
import numpy as np
from covariate_regulator import evaluate

def run(x,c,**kw):
    return evaluate(x,['T','R','A','B'],{'T':1,'R':1,'A':1,'B':-1},[0,1,2],c,**(dict(perturbed_gene='T',regulator='R',data_class='synthetic')|kw))
class Tests(unittest.TestCase):
    def fixture(self):
        return np.random.default_rng(7).normal(size=(4,6)),np.array([1.,4.,2.,6.,3.,5.])
    def test_exclusion(self):
        x,c=self.fixture(); a=run(x,c); x[:2]+=100000; self.assertEqual(a,run(x,c)); self.assertEqual(a['excluded'],['R','T'])
    def test_exact_oracle(self):
        rng=np.random.default_rng(1207)
        for _ in range(40):
            x=rng.normal(size=(4,6));c=rng.normal(size=6);a=run(x,c)
            score=(x[2]-x[3])/2; design=np.column_stack([np.ones(6),c]); residual=score-design@np.linalg.lstsq(design,score,rcond=None)[0]
            for key,v in [('unadjusted',score),('covariate_residual_score',residual)]:
                obs=v[:3].mean()-v[3:].mean(); null=[v[list(ix)].mean()-np.delete(v,ix).mean() for ix in itertools.combinations(range(6),3)]
                self.assertAlmostEqual(a[key]['effect'],obs,places=12);self.assertEqual(a[key]['extreme'],sum(abs(t)>=abs(obs)-1e-12 for t in null))
    def test_invalid(self):
        x,c=self.fixture()
        for cc in [np.ones(6),[1,2],np.array([1,2,3,4,5,np.nan])]:
            with self.assertRaises(ValueError):run(x,cc)
        with self.assertRaises(ValueError):run(x,c,data_class='real')
    def test_gate(self):
        x,c=self.fixture();a=run(x,c);self.assertEqual(a['authorization'],'NOT_AUTHORIZED');self.assertEqual(a['allocations'],20)
if __name__=='__main__':unittest.main()
