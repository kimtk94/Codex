import unittest, numpy as np
from longitudinal_contract import summarize
class Test(unittest.TestCase):
    def setUp(self):
        self.v=['T0','T1','T2','T3'];self.rng=np.random.default_rng(9);self.x=self.rng.normal(size=(6,4));self.y=self.rng.normal(size=(6,4));self.z=self.rng.normal(size=(6,4))
    def records(self,a):return [dict(subject=f'S{i}',visit=v,value=float(a[i,j])) for i in range(6) for j,v in enumerate(self.v)]
    def runx(self,x=None,y=None,z=None):return summarize(self.records(self.y if y is None else y),self.records(self.x if x is None else x),self.v,None if z is None else {'c':self.records(z)})
    def test_order(self):self.assertEqual(self.runx(),summarize(self.records(self.y)[::-1],self.records(self.x),self.v))
    def test_no_inference(self):self.assertFalse(self.runx()['association_inference_authorized']);self.assertFalse(self.runx()['causal_inference_authorized'])
    def test_duplicate(self):
        a=self.records(self.x);self.assertRaises(ValueError,summarize,self.records(self.y),a+[a[0]],self.v)
    def test_unmatched(self):self.assertRaises(ValueError,summarize,self.records(self.y),self.records(self.x)[:-1],self.v)
    def test_grid(self):self.assertRaises(ValueError,summarize,self.records(self.y)[:-1],self.records(self.x)[:-1],self.v)
    def test_wrong_visit(self):
        a=self.records(self.x);a[0]['visit']='X';self.assertRaises(ValueError,summarize,self.records(self.y),a,self.v)
    def test_nonfinite(self):
        a=self.records(self.x);a[0]['value']=float('nan');self.assertRaises(ValueError,summarize,self.records(self.y),a,self.v)
    def test_functional(self):
        a=self.records(self.x);a[0]['functional_evidence']='predicted';self.assertRaises(ValueError,summarize,self.records(self.y),a,self.v)
    def test_constant(self):self.assertIsNone(self.runx(x=np.ones((6,4)))['correlations']['within_time'])
    def test_time_only(self):self.assertIsNone(self.runx(x=np.tile(np.arange(4),(6,1)))['correlations']['within_time'])
    def test_subject_only(self):self.assertIsNone(self.runx(x=np.tile(np.arange(6)[:,None],(1,4)))['correlations']['within'])
    def test_confounded_cov(self):self.assertRaises(ValueError,self.runx,z=np.tile(np.arange(4),(6,1)))
    def test_covariate_oracle(self):
        n,t=self.x.shape;a=np.column_stack([np.repeat(np.eye(n),t,axis=0),np.tile(np.eye(t)[:,1:],(n,1)),self.z.ravel()]); q=np.linalg.qr(a)[0]
        x=self.x.ravel();y=self.y.ravel();x=x-q@(q.T@x);y=y-q@(q.T@y)
        self.assertAlmostEqual(self.runx(z=self.z)['correlations']['within_time_covariate'],np.corrcoef(x,y)[0,1],places=12)
    def test_additive_invariance(self):
        s=np.arange(6)[:,None];v=np.arange(4)[None,:];self.assertAlmostEqual(self.runx()['correlations']['within_time'],self.runx(x=self.x+100*s+20*v,y=self.y-20*s+80*v)['correlations']['within_time'],places=12)
    def test_scale_invariance(self):self.assertAlmostEqual(self.runx()['correlations']['within_time'],self.runx(x=self.x*1e-60,y=self.y*1e60)['correlations']['within_time'],places=12)
    def test_missing_cov(self):self.assertRaises(ValueError,summarize,self.records(self.y),self.records(self.x),self.v,{'c':self.records(self.z)[:-1]})
if __name__=='__main__':unittest.main()
