import unittest
from matched_matrix import matched_association

def fixture():
    n=8
    s=[str(i) for i in range(n)]
    c=[-1,-1,-1,-1,1,1,1,1]
    a=[-1,-1,1,1,-1,-1,1,1]
    b=[-1,1,-1,1,-1,1,-1,1]
    meta=dict(data_class='synthetic',host_scale='normalized_log_expression',microbe_assay='16S',feature_level='ASV',functional_evidence='none')
    def obj(prefix,features,values):
        return dict(samples=[dict(sample=prefix+i,subject=i,timepoint='T0') for i in s],row_ids=[prefix+i for i in s],features=features,values=values)
    h=obj('h',['confounded','signal','constant'],[[3*c[i]+a[i],b[i],5] for i in range(n)])
    m=obj('m',['taxon1','taxon2','absent'],[[2**(5+3*c[i]+b[i]),32,0] for i in range(n)])
    cov=dict(subjects=s,names=['c'],values=[[v] for v in c])
    return meta,h,m,cov

class TestMatchedMatrix(unittest.TestCase):
    def test_confounding(self):
        r=matched_association(*fixture()); a=r['rows'][0]; b=r['rows'][2]
        self.assertAlmostEqual(a['pearson'],.9)
        self.assertAlmostEqual(a['partial'],0)
        self.assertAlmostEqual(b['partial'],1)
        self.assertEqual(r['removed_all_zero'],['absent'])
        self.assertIsNone(r['rows'][4]['partial'])
        self.assertFalse(r['association_inference_authorized'])
    def test_reorder(self):
        meta,h,m,c=fixture();a=matched_association(meta,h,m,c)
        m['samples'].reverse();m['row_ids'].reverse();m['values'].reverse()
        c['subjects'].reverse();c['values'].reverse()
        self.assertEqual(a,matched_association(meta,h,m,c))
    def test_depth(self):
        meta,h,m,c=fixture();a=matched_association(meta,h,m,c)
        m['values']=[[v*(i+1) for v in row] for i,row in enumerate(m['values'])]
        b=matched_association(meta,h,m,c)
        self.assertAlmostEqual(a['rows'][0]['partial'],b['rows'][0]['partial'])
    def test_unmatched(self):
        meta,h,m,c=fixture();m['samples'][0]['timepoint']='T1'
        with self.assertRaisesRegex(ValueError,'unmatched'):matched_association(meta,h,m,c)
    def test_repeated(self):
        meta,h,m,c=fixture();m['samples'][0]['subject']='1'
        with self.assertRaises(ValueError):matched_association(meta,h,m,c)
    def test_row_id(self):
        meta,h,m,c=fixture();m['row_ids'][0]='unknown'
        with self.assertRaisesRegex(ValueError,'IDs mismatch'):matched_association(meta,h,m,c)
    def test_covariate_rank(self):
        meta,h,m,c=fixture();c['names']=['x','y'];c['values']=[[v[0],2*v[0]] for v in c['values']]
        with self.assertRaisesRegex(ValueError,'rank deficient'):matched_association(meta,h,m,c)
    def test_covariate_constant(self):
        meta,h,m,c=fixture();c['values']=[[1]]*8
        with self.assertRaisesRegex(ValueError,'constant covariate'):matched_association(meta,h,m,c)
    def test_covariate_explained(self):
        meta,h,m,c=fixture();h['values']=[[v[0],v[0],v[0]] for v in c['values']]
        self.assertTrue(all(v['partial'] is None for v in matched_association(meta,h,m,c)['rows']))
    def test_no_covariates(self):
        meta,h,m,c=fixture();c['names']=[];c['values']=[[]]*8
        for r in matched_association(meta,h,m,c)['rows']:
            self.assertEqual(r['pearson'],r['partial'])
    def test_gates(self):
        for k,v in [('data_class','real'),('functional_evidence','predicted'),('host_scale','counts')]:
            meta,h,m,c=fixture();meta[k]=v
            with self.assertRaises(ValueError):matched_association(meta,h,m,c)
