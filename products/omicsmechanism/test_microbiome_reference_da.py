import unittest, math
from microbiome_reference_da import reference_da


def fixture(design='independent'):
    specs={'independent':[(0,8,4)],'paired':[(i,2,1) for i in range(4)],
           'blocked':[(0,3,1),(1,4,2)]}[design]
    samples=[]
    for b,n,k in specs:
        for j in range(n):
            i=len(samples)
            s=dict(id=str(i),subject=str(b) if design=='paired' else str(i),group='A' if j<k else 'B')
            if design=='blocked':s['block']=str(b)
            samples.append(s)
    m=dict(data_class='synthetic',assay='16S',feature_level='ASV',
           features=['ref','target','stable','other'],samples=samples,design=design,
           assignment='randomized',numerator='A',denominator='B',
           reference='ref',tested_features=['target','stable'])
    x=[[16,64 if s['group']=='A' else 16,16,0] for s in samples]
    return m,x

class TestReferenceDA(unittest.TestCase):
    def test_oracle(self):
        r=reference_da(*fixture())
        self.assertEqual(r['allocations'],70)
        self.assertEqual(r['rows'][0]['effect_log2_ratio'],2)
        self.assertEqual(r['rows'][0]['ratio_of_geometric_ratios'],4)
        self.assertEqual(r['rows'][0]['extreme'],2)
        self.assertAlmostEqual(r['rows'][0]['bh'],4/70)
        self.assertAlmostEqual(r['rows'][0]['by'],6/70)
        self.assertEqual(r['rows'][1]['p_exact'],1)
        self.assertEqual(r['untested_features'],['other'])
        self.assertFalse(r['absolute_abundance_inference_authorized'])
        self.assertFalse(r['reference_stability_validated'])
    def test_designs(self):
        for d,k in [('paired',16),('blocked',18)]:
            r=reference_da(*fixture(d))
            self.assertEqual(r['allocations'],k)
            self.assertEqual(r['rows'][0]['effect_log2_ratio'],2)
    def test_depth(self):
        m,x=fixture()
        a=reference_da(m,x);b=reference_da(m,[[v*(i+1) for v in row] for i,row in enumerate(x)])
        self.assertEqual(a,b)
    def test_reverse(self):
        m,x=fixture('blocked');a=reference_da(m,x)
        m['numerator'],m['denominator']='B','A'
        b=reference_da(m,x)
        self.assertEqual(a['rows'][0]['effect_log2_ratio'],-b['rows'][0]['effect_log2_ratio'])
        self.assertEqual(a['rows'][0]['p_exact'],b['rows'][0]['p_exact'])
    def test_order(self):
        m,x=fixture('blocked');a=reference_da(m,x)
        m['samples'].reverse()
        self.assertEqual(a,reference_da(m,list(reversed(x))))
    def test_zero_family(self):
        for j in (0,1,2):
            m,x=fixture();x[0][j]=0
            with self.assertRaisesRegex(ValueError,'zero in fixed'):reference_da(m,x)
    def test_reference(self):
        for f in ('target','absent',None):
            m,x=fixture();m['reference']=f
            with self.assertRaises(ValueError):reference_da(m,x)
    def test_invalid_family(self):
        for t in ([],['target','target'],['absent']):
            m,x=fixture();m['tested_features']=t
            with self.assertRaises(ValueError):reference_da(m,x)
    def test_gates(self):
        for f,v in [('data_class','real'),('assignment','observational'),('feature_level','species')]:
            m,x=fixture();m[f]=v
            with self.assertRaises(ValueError):reference_da(m,x)
        m,x=fixture('blocked');m['samples'][0]['group']='B'
        with self.assertRaises(ValueError):reference_da(m,x)
    def test_reference_dependence(self):
        m,x=fixture()
        for i,s in enumerate(m['samples']):
            x[i]=[64 if s['group']=='A' else 16,16,16,0]
        r=reference_da(m,x)
        self.assertEqual(r['rows'][0]['effect_log2_ratio'],-2)
        self.assertEqual(r['rows'][1]['effect_log2_ratio'],-2)
        self.assertFalse(r['reference_stability_validated'])
