import unittest
from test_input_preflight import fixture
from integration_preflight import exact_signed, matched_contract

class TestExact(unittest.TestCase):
    def test_independent_oracle(self):
        m,x=fixture(); x[0]=[4,1,3,2]
        r=exact_signed(m,x,{'G1':1}); self.assertEqual(r['effect'],2); self.assertEqual(r['p_exact'],2/6)
        self.assertFalse(r['scientific_significance_authorized'])
    def test_paired_blocked(self):
        for design in ('paired','blocked'):
            m,x=fixture(design); x[0]=[4,1,3,2]
            r=exact_signed(m,x,{'G1':1}); self.assertEqual(r['allocations'],4); self.assertEqual(r['p_exact'],.5)
    def test_reverse(self):
        m,x=fixture(); a=exact_signed(m,x,{'G1':1,'G2':-1}); m['numerator'],m['denominator']=m['denominator'],m['numerator']; b=exact_signed(m,x,{'G1':1,'G2':-1})
        self.assertEqual(a['effect'],-b['effect']); self.assertEqual(a['p_exact'],b['p_exact'])
    def test_zero(self):
        m,x=fixture(); x[0]=[0]*4; self.assertEqual(exact_signed(m,x,{'G1':1})['p_exact'],1)
    def test_bad_targets(self):
        m,x=fixture()
        for t in ({},{'absent':1},{'G1':True},{'G1':0}):
            with self.assertRaises(ValueError): exact_signed(m,x,t)
    def test_caps(self):
        m,x=fixture(); m['samples']=[dict(id=str(i),subject=str(i),group='A' if i<10 else 'B') for i in range(20)]
        with self.assertRaisesRegex(ValueError,'allocation cap'): exact_signed(m,[[0]*20]*2,{'G1':1})
    def test_malformed(self):
        m,x=fixture()
        with self.assertRaises(ValueError): exact_signed(m,None,{'G1':1})
        m['samples'][0]['group']=[]
        with self.assertRaises(ValueError): exact_signed(m,x,{'G1':1})

class TestMatched(unittest.TestCase):
    def setUp(self):
        self.h=[dict(sample='h'+str(i),subject=str(i),timepoint='T0') for i in range(4)]
        self.m=[dict(sample='m'+str(i),subject=str(i),timepoint='T0') for i in reversed(range(4))]
    def test_match_order(self):
        r=matched_contract(self.h,self.m); self.assertEqual([p['microbe'] for p in r['pairs']],['m0','m1','m2','m3']); self.assertFalse(r['association_inference_authorized'])
    def test_unmatched(self):
        self.m[0]['subject']='other'
        with self.assertRaisesRegex(ValueError,'unmatched'): matched_contract(self.h,self.m)
    def test_timepoint(self):
        self.m[0]['timepoint']='T1'
        with self.assertRaisesRegex(ValueError,'unmatched'): matched_contract(self.h,self.m)
    def test_repeated_subject(self):
        self.m[0]['subject']=self.m[1]['subject']
        with self.assertRaises(ValueError): matched_contract(self.h,self.m)
    def test_bad_schema(self):
        self.m[0]['batch']='x'
        with self.assertRaises(ValueError): matched_contract(self.h,self.m)
