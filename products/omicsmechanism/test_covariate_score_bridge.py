import unittest
from fractions import Fraction as F
from itertools import combinations
from test_sample_score_bridge import fixture
from covariate_score_bridge import pin, run, exact_residual

class Tests(unittest.TestCase):
    def setUp(self):
        self.c,self.m,self.x=fixture();self.v={k:dict(name='baseline',timing='pre_treatment_declared',sample_ids=a['sample_ids'][:],values=[1,4,2,6,3,5]) for k,a in self.x.items()};self.h=pin(self.c,self.m,self.v)
    def go(self):return run(self.c,self.m,self.v,self.h,self.x)
    def test_oracle(self):
        # Independent pairwise covariance identity and direct means for each assignment.
        s=[F(8),F(4),F(9),F(1),F(3),F(2)];c=[F(v) for v in self.v['case1']['values']];n=len(c)
        beta=sum((s[i]-s[j])*(c[i]-c[j]) for i,j in combinations(range(n),2))/sum((c[i]-c[j])**2 for i,j in combinations(range(n),2));r=[a-beta*b for a,b in zip(s,c)]
        def stat(t):return sum(r[i] for i in t)/3-sum(r[i] for i in range(n) if i not in t)/3
        obs=stat((0,1,2));expected=sum(abs(stat(t))>=abs(obs) for t in combinations(range(n),3));out=exact_residual(s,c,[0,1,2]);self.assertEqual((out['effect'],out['extreme']),(float(obs),expected))
    def test_target_invariance(self):
        a=self.go()['rows'][0]['methods'];self.x['case1']['expression'][0]=[1e50]*6;b=self.go()['rows'][0]['methods'];self.assertEqual(a['signed_mean'],b['signed_mean']);self.assertEqual(a['unsigned_mean'],b['unsigned_mean']);self.assertNotEqual(a['self_expression'],b['self_expression'])
    def test_partial_null(self):self.assertIsNone(self.go()['outcomes'][2]['by_method']['signed_mean'])
    def test_full_null(self):
        self.c['prior']['regulons']['C']=[dict(gene='X',sign=1,edge_id='new1'),dict(gene='Y',sign=1,edge_id='new2')];self.x['case3']['expression'][3]=[0,2,1,3,0,2];self.x['case3']['expression'][4]=[1,0,3,2,4,1];self.h=pin(self.c,self.m,self.v);self.assertEqual(set(self.go()['outcomes'][2]['by_method']['signed_mean']),{'A','B','C'})
    def test_fully_explained(self):self.assertIsNone(exact_residual([2*x+1 for x in range(6)],list(range(6)),[0,1,2]))
    def test_axis(self):self.v['case1']['sample_ids'].reverse();self.assertRaises(ValueError,pin,self.c,self.m,self.v)
    def test_timing(self):self.v['case1']['timing']='post_treatment';self.assertRaises(ValueError,pin,self.c,self.m,self.v)
    def test_drift(self):self.v['case1']['values'][0]=99;self.assertRaises(ValueError,self.go)
    def test_constant(self):self.v['case1']['values']=[1]*6;self.assertRaises(ValueError,pin,self.c,self.m,self.v)
    def test_nonfinite(self):self.v['case1']['values'][0]=float('nan');self.assertRaises(ValueError,pin,self.c,self.m,self.v)
    def test_paired_rejected(self):
        k='case1';m=self.m[k];m['design']='paired';units=['p0','p1','p2'];self.c['benchmark']['holdout'][0]['unit_ids']=units
        for i,s in enumerate(m['samples']):s['subject']=units[i%3]
        self.assertRaises(ValueError,pin,self.c,self.m,self.v)
    def test_no_auth(self):self.assertTrue(all(self.go()[k] is False for k in ('scientific_validation_authorized','external_acquisition_authorized','causal_inference_authorized')))
    def test_missing_case(self):del self.x['case1'];self.assertEqual(self.go()['benchmark']['observed_cases'],3)
    def test_repeat(self):self.assertEqual(self.go(),self.go())
if __name__=='__main__':unittest.main()
