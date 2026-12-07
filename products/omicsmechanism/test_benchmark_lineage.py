import unittest
import copy
import benchmark_metrics as legacy
from benchmark_lineage import screen,null_bounds

def case(k):
    return dict(case_id='case'+k,domain='bulk',study_group='study'+k,sample_ids=['sample'+k,'ctrl'+k],control_sample_ids=['ctrl'+k],run_ids=['run'+k],unit_ids=['unit'+k],control_pool_ids=['pool'+k],prior_overlap='clear',training_overlap='clear',selection_overlap='clear',rights='reviewed',assignment='reviewed',metadata_complete=True)

def row(s,c,v):return dict(study_group=s,contrast=c,any_significant=v)
class Test(unittest.TestCase):
    def test_disjoint_not_authorized(self):
        r=screen([case('1')],[case('2')]);self.assertEqual(r['status'],'DECLARED_LINEAGE_DISJOINT_ONLY');self.assertFalse(r['external_acquisition_authorized']);self.assertFalse(r['scientific_validation_authorized'])
    def test_shared_fields(self):
        for k in ('study_group','run_ids','unit_ids','control_pool_ids'):
            with self.subTest(k=k):
                a,b=case('1'),case('2');b[k]=a[k];self.assertIn(k,screen([a],[b])['overlaps'])
    def test_shared_control_sample(self):
        a,b=case('1'),case('2');b['sample_ids']=['sample2','sample1'];b['control_sample_ids']=['sample1'];self.assertEqual(screen([a],[b])['overlaps']['samples'],['sample1'])
    def test_control_not_in_sample(self):
        b=case('2');b['control_sample_ids']=['sample1'];self.assertRaises(ValueError,screen,[case('1')],[b])
    def test_legacy_cross_field(self):
        a=dict(study='s1',sample_ids=['sample1'],control_pool_ids=['c1']);b=dict(study='s2',sample_ids=['sample2'],control_pool_ids=['sample1']);self.assertTrue(legacy.check_split([a],[b]))
    def test_prior_leakage(self):
        for k in ('prior_overlap','training_overlap','selection_overlap'):
            b=case('2');b[k]='overlap';self.assertEqual(screen([case('1')],[b])['status'],'STRUCTURAL_HOLD')
    def test_unknowns(self):
        b=case('2');b.update(rights='unknown',assignment='unknown',metadata_complete=False,prior_overlap='unknown');self.assertEqual(len(screen([case('1')],[b])['unresolved']),4)
    def test_duplicate(self):self.assertRaises(ValueError,screen,[case('1')],[case('1')])
    def test_duplicate_ids(self):
        b=case('2');b['run_ids']=['x','x'];self.assertRaises(ValueError,screen,[case('1')],[b])
    def test_missing_schema(self):
        b=case('2');del b['run_ids'];self.assertRaises(ValueError,screen,[case('1')],[b])
    def test_hash_changes(self):
        a,b=case('1'),case('2');h=screen([a],[b])['manifest_sha256'];self.assertEqual(h,screen([copy.deepcopy(a)],[copy.deepcopy(b)])['manifest_sha256']);b['rights']='unknown';self.assertNotEqual(h,screen([a],[b])['manifest_sha256'])
    def test_missing_bounds(self):
        r=null_bounds([row('s1','1',True),row('s1','2',None),row('s2','1',None),row('s3','1',False)]);self.assertEqual(r['study_any_positive_bounds'],[1/3,2/3]);self.assertEqual(r['contrast_any_positive_bounds'],[.25,.75])
    def test_group_vs_contrast(self):
        r=null_bounds([row('s1',str(i),False) for i in range(99)]+[row('s2','1',True)]);self.assertEqual(r['study_any_positive_bounds'],[.5,.5]);self.assertEqual(r['contrast_any_positive_bounds'],[.01,.01])
    def test_null_duplicate(self):self.assertRaises(ValueError,null_bounds,[row('s1','1',True),row('s1','1',False)])
    def test_null_bad_flag(self):self.assertRaises(ValueError,null_bounds,[row('s1','1',1)])
    def test_all_missing(self):self.assertEqual(null_bounds([row('s1','1',None)])['study_any_positive_bounds'],[0,1])
if __name__=='__main__':unittest.main()
