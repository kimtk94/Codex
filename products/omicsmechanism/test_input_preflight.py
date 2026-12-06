import copy
import math
import unittest
from input_preflight import sample_preflight, microbiome_qc


def fixture(design='independent'):
    s=[{'id':f's{i}','subject':f'u{i}','group':'A' if i%2==0 else 'B'} for i in range(4)]
    if design=='paired':
        for i,r in enumerate(s): r['subject']=f'u{i//2}'
    if design=='blocked':
        for i,r in enumerate(s): r['block']=f'b{i//2}'
    return dict(data_class='synthetic',species='Homo sapiens',namespace='HGNC_symbol',scale='normalized_log_expression',genes=['G1','G2'],samples=s,design=design,assignment='randomized',numerator='A',denominator='B'),[[1,2,3,4],[4,3,2,1]]

class TestSample(unittest.TestCase):
    def test_designs(self):
        for d,n in [('independent',6),('paired',4),('blocked',4)]:
            r=sample_preflight(*fixture(d)); self.assertEqual(r['allocations'],n); self.assertFalse(r['scientific_significance_authorized'])
    def test_confounding(self):
        m,x=fixture('blocked'); m['samples'][1]['group']='A'; m['samples'][2]['group']='B'
        with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_pairs(self):
        m,x=fixture('paired'); m['samples'][0]['subject']='extra'
        with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_duplicates(self):
        for field in ('id','subject'):
            m,x=fixture(); m['samples'][1][field]=m['samples'][0][field]
            with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_invalid_expression(self):
        for bad in (float('nan'),float('inf'),True,'1',10**200):
            m,x=fixture(); x[0][0]=bad
            with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_shape(self):
        m,x=fixture(); x[0].pop()
        with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_metadata(self):
        for field,value in [('data_class','real'),('assignment','observational'),('covariates',[]),('scale','counts'),('numerator','B')]:
            m,x=fixture(); m[field]=value
            with self.assertRaises(ValueError): sample_preflight(m,x)
    def test_unmodeled_batch(self):
        m,x=fixture(); m['samples'][0]['block']='b'
        with self.assertRaises(ValueError): sample_preflight(m,x)

class TestMicrobiome(unittest.TestCase):
    def setUp(self):
        self.m=dict(data_class='synthetic',assay='16S',feature_level='ASV',features=['a','b','c'],samples=['x','y'])
    def test_analytic(self):
        r=microbiome_qc(self.m,[[2,2,0],[4,0,0]])
        self.assertAlmostEqual(r['alpha'][0]['shannon'],math.log(2)); self.assertEqual(r['alpha'][1]['observed'],1)
        self.assertAlmostEqual(r['distances'][0]['bray_curtis_relative'],.5)
        self.assertEqual(r['all_zero_features'],['c']); self.assertFalse(r['differential_abundance_authorized'])
        for z in r['clr']: self.assertAlmostEqual(sum(z),0)
    def test_depth(self):
        r=microbiome_qc(self.m,[[1,2,0],[10,20,0]])
        self.assertAlmostEqual(r['distances'][0]['bray_curtis_relative'],0)
        self.assertGreater(r['distances'][0]['aitchison_pseudocount'],0)
    def test_identical(self):
        r=microbiome_qc(self.m,[[1,2,0],[1,2,0]])
        self.assertEqual(r['distances'][0]['aitchison_pseudocount'],0)
    def test_shotgun(self):
        self.m.update(assay='shotgun',feature_level='species')
        self.assertEqual(microbiome_qc(self.m,[[1,2,0],[1,2,0]])['assay'],'shotgun')
    def test_reject_counts(self):
        for row in ([0,0,0],[-1,2,0],[1.5,2,0],[True,2,0],[1,2],[2**53,2,0]):
            with self.assertRaises(ValueError): microbiome_qc(self.m,[row,[1,2,0]])
    def test_reject_metadata(self):
        for key,value in [('assay','shotgun'),('data_class','real'),('features',['a','a','c']),('samples',['x','x'])]:
            m=copy.deepcopy(self.m); m[key]=value
            with self.assertRaises(ValueError): microbiome_qc(m,[[1,2,0],[1,2,0]])
    def test_pseudocount(self):
        for p in (0,-1,float('nan'),True):
            with self.assertRaises(ValueError): microbiome_qc(self.m,[[1,2,0],[1,2,0]],p)

if __name__=='__main__': unittest.main()
