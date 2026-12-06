import copy
import unittest
from microbiome_randomization import clr_randomization

def fixture(design='independent'):
    specs={'independent':[(0,6,3)],'paired':[(i,2,1) for i in range(3)],'blocked':[(0,3,1),(1,4,2)]}[design]
    samples=[]
    for b,n,k in specs:
        for j in range(n):
            i=len(samples)
            s=dict(id=str(i),subject=str(b) if design=='paired' else str(i),group='A' if j<k else 'B')
            if design=='blocked':s['block']=str(b)
            samples.append(s)
    m=dict(data_class='synthetic',assay='16S',feature_level='ASV',features=['x','y','z','absent'],samples=samples,design=design,assignment='randomized',numerator='A',denominator='B')
    x=[[1+i%3,2+i,0 if i%2 else 3,0] for i in range(len(samples))]
    return m,x

class TestMicrobiomeRandomization(unittest.TestCase):
    def test_designs(self):
        for design,k in [('independent',20),('paired',8),('blocked',18)]:
            r=clr_randomization(*fixture(design))
            self.assertEqual(r['allocations'],k)
            self.assertEqual(r['removed_all_zero'],['absent'])
            self.assertFalse(r['scientific_significance_authorized'])
            self.assertTrue(0<=r['partial_r2']<=1)
            self.assertEqual(r['dispersion']['status'],'JOINT_NULL_LABEL_CONTRAST' if design=='independent' else 'UNSUPPORTED_DESIGN')
    def test_depth_invariance(self):
        m,x=fixture()
        a=clr_randomization(m,x);b=clr_randomization(m,[[v*(i+2) for v in row] for i,row in enumerate(x)])
        self.assertAlmostEqual(a['partial_r2'],b['partial_r2'])
        self.assertEqual(a['extreme'],b['extreme'])
        self.assertEqual(a['dispersion']['extreme'],b['dispersion']['extreme'])
    def test_reverse(self):
        m,x=fixture();a=clr_randomization(m,x);m['numerator'],m['denominator']='B','A';b=clr_randomization(m,x)
        self.assertAlmostEqual(a['partial_r2'],b['partial_r2'])
        self.assertEqual(a['extreme'],b['extreme'])
        self.assertAlmostEqual(a['dispersion']['mean_distance_difference'],-b['dispersion']['mean_distance_difference'])
    def test_order(self):
        m,x=fixture('blocked');a=clr_randomization(m,x);m['samples'].reverse();b=clr_randomization(m,list(reversed(x)))
        self.assertEqual(a['extreme'],b['extreme']);self.assertAlmostEqual(a['partial_r2'],b['partial_r2'])
    def test_perfect(self):
        m,x=fixture();x=[[1,1,0,0]]*3+[[4,1,0,0]]*3
        r=clr_randomization(m,x);self.assertEqual(r['extreme'],2);self.assertEqual(r['p_exact'],.1)
        self.assertIsNone(r['pseudo_f']);self.assertEqual(r['pseudo_f_status'],'UNBOUNDED_OR_NEAR_PERFECT')
    def test_zero_variance(self):
        m,x=fixture()
        with self.assertRaisesRegex(ValueError,'zero within'):clr_randomization(m,[[1,2,0,0]]*6)
    def test_rejection(self):
        for field,value in [('data_class','real'),('assignment','observational'),('design','other'),('assay','shotgun')]:
            m,x=fixture();m[field]=value
            with self.assertRaises(ValueError):clr_randomization(m,x)
        m,x=fixture('blocked');m['samples'][0]['group']='B'
        with self.assertRaisesRegex(ValueError,'confounded'):clr_randomization(m,x)
        m,x=fixture();x[0]=[0]*4
        with self.assertRaises(ValueError):clr_randomization(m,x)
    def test_work_cap(self):
        m,x=fixture();m['samples']=[dict(id=str(i),subject=str(i),group='A' if i<10 else 'B') for i in range(20)]
        with self.assertRaisesRegex(ValueError,'work cap'):clr_randomization(m,[[1,2,3,0]]*20)
    def test_dispersion_is_not_pure(self):
        r=clr_randomization(*fixture())
        self.assertFalse(r['dispersion']['pure_dispersion_inference_authorized'])
        self.assertFalse(r['differential_abundance_authorized'])
