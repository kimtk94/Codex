import unittest
import copy
from fractions import Fraction
from score_provenance import prepare,run,METHODS
from test_frozen_benchmark import fixture


def config():
    s=fixture();s.update(methods=METHODS[:],primary='signed_mean',baseline='unsigned_mean')
    edges={'A':[('A',1),('B',1),('X',1),('Y',-1)],'B':[('A',1),('B',1),('X',-1),('Y',1)],'C':[('A',1),('Z',1),('W',-1)]}
    p={r:[dict(gene=g,sign=v,edge_id=f'{r}:{i}') for i,(g,v) in enumerate(es)] for r,es in edges.items()}
    return dict(benchmark=s,prior=dict(source='PROJECT_AUTHORED_FIXTURE',version='fixture-v1',data_class='synthetic',regulons=p),gene_universes={k:['A','B','C','X','Y'] for k in ('case1','case2')},statistic_type='synthetic_signed_statistic',contrast_orientation='treated_minus_control')


def inputs():return {'case1':{'A':-100,'B':2,'C':1,'X':-4,'Y':6},'case2':{'A':-90,'B':2,'C':1,'X':-2,'Y':4}}

class Tests(unittest.TestCase):
    def setUp(self):self.c=config();self.h=prepare(self.c);self.i=inputs()
    def go(self):return run(self.c,self.h,self.i)
    def test_known(self):
        o=self.go()['outcomes'][0]['by_method'];self.assertEqual(o['signed_mean'],{'A':-8/3,'B':5});self.assertEqual(o['unsigned_mean'],{'A':4/3,'B':1});self.assertEqual(o['self_expression']['A'],-100)
    def test_target_invariance(self):
        before=self.go();self.i['case1']['A']=1e50;after=self.go()
        for m in METHODS[:2]:self.assertEqual(before['outcomes'][0]['by_method'][m],after['outcomes'][0]['by_method'][m])
        self.assertNotEqual(before['outcomes'][0]['by_method']['self_expression'],after['outcomes'][0]['by_method']['self_expression']);self.assertEqual(before['ledger'][0]['mechanism_input_sha256'],after['ledger'][0]['mechanism_input_sha256'])
    def test_edge_ledger(self):
        a,b,c=self.go()['ledger'][0]['edge_ledger'];self.assertEqual(a['excluded_edge_ids'],['A:0']);self.assertEqual(b['excluded_edge_ids'],['B:0','B:1']);self.assertEqual(c['missing_edge_ids'],['C:1','C:2']);self.assertEqual(c['status'],'NOT_SCORED')
    def test_null_unknown(self):
        r=self.go();self.assertEqual(r['null_inference'],'NOT_COMPUTED_UNCALIBRATED');self.assertTrue(all(v['contrast_any_positive_bounds']==[0,1] for v in r['benchmark']['null_by_method'].values()))
    def test_no_auth(self):self.assertTrue(all(self.go()[k] is False for k in ('scientific_validation_authorized','causal_inference_authorized','external_acquisition_authorized')))
    def test_prior_drift(self):self.c['prior']['regulons']['A'][1]['sign']=-1;self.assertRaises(ValueError,self.go)
    def test_prior_version(self):self.c['prior']['version']='fixture-v2';self.assertRaises(ValueError,self.go)
    def test_duplicate_conflict(self):self.c['prior']['regulons']['A'].append(dict(gene='X',sign=-1,edge_id='new'));self.assertRaises(ValueError,prepare,self.c)
    def test_edge_id(self):self.c['prior']['regulons']['A'][0]['edge_id']='B:0';self.assertRaises(ValueError,prepare,self.c)
    def test_non_synthetic(self):self.c['prior']['source']='external';self.assertRaises(ValueError,prepare,self.c)
    def test_missing_stat(self):del self.i['case1']['X'];self.assertRaises(ValueError,self.go)
    def test_extra_stat(self):self.i['case1']['UNKNOWN']=1;self.assertRaises(ValueError,self.go)
    def test_nonfinite(self):self.i['case1']['X']=float('nan');self.assertRaises(ValueError,self.go)
    def test_orientation(self):self.c['contrast_orientation']='control_minus_treated';self.assertRaises(ValueError,prepare,self.c)
    def test_missing_case(self):del self.i['case2'];r=self.go();self.assertEqual(r['benchmark']['observed_cases'],1);self.assertEqual(len(r['benchmark']['missing_method_outcomes']),9)
    def test_null_input_rejected(self):self.i['case3']={};self.assertRaises(ValueError,self.go)
    def test_repeat(self):self.assertEqual(self.go(),self.go())
    def test_reference(self):
        for record in self.go()['outcomes']:
            stats=self.i[record['case_id']];target='A'
            for reg,score in record['by_method']['signed_mean'].items():
                edges=[e for e in self.c['prior']['regulons'][reg] if e['gene'] not in {reg,target} and e['gene'] in stats]
                self.assertEqual(score,float(sum(Fraction(stats[e['gene']])*e['sign'] for e in edges)/len(edges)))
if __name__=='__main__':unittest.main()
