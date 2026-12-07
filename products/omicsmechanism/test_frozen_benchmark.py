import copy
import unittest
from frozen_benchmark import freeze,evaluate
from test_benchmark_lineage import case


def fixture():
    return dict(data_class='synthetic',domain='bulk',calibration=[case('0')],holdout=[case(str(i)) for i in range(1,5)],roster=[dict(case_id='case'+str(i),role='perturbation' if i<3 else 'null',target='A' if i<3 else None,expected_sign=-1 if i<3 else None) for i in range(1,5)],universe=['A','B','C'],methods=['product','baseline'],primary='product',baseline='baseline')


def outcomes():
    return [dict(case_id='case1',by_method={'product':{'A':-3},'baseline':{'A':-1,'B':3}}),dict(case_id='case2',by_method={'baseline':{'A':-3}}),dict(case_id='case3',by_method={'product':{'A':.01,'B':.8,'C':.9},'baseline':{'A':.9,'B':.8,'C':.9}})]


class Test(unittest.TestCase):
    def setUp(self):self.s=fixture();self.h=freeze(self.s);self.o=outcomes()
    def runx(self):return evaluate(self.s,self.h,self.o)
    def test_known_delta(self):
        r=self.runx();self.assertEqual(r['paired']['study_macro_delta_mrr'],-.25);self.assertEqual(r['paired']['contrasts'],2);self.assertEqual(r['paired']['methods']['product']['covered'],.5)
    def test_missing_preserved(self):
        r=self.runx();self.assertEqual((r['roster_cases'],r['observed_cases'],len(r['missing_method_outcomes'])),(4,3,3));self.assertEqual(r['null_by_method']['product']['contrast_any_positive_bounds'],[.5,1]);self.assertEqual(r['null_by_method']['baseline']['contrast_any_positive_bounds'],[0,.5])
    def test_no_authorization(self):
        r=self.runx();self.assertFalse(r['external_acquisition_authorized']);self.assertFalse(r['scientific_validation_authorized'])
    def test_frozen_mutation(self):
        for key,value in [('universe',['B','A','C']),('primary','baseline'),('data_class','real')]:
            with self.subTest(key=key):
                s=copy.deepcopy(self.s);s[key]=value;self.assertRaises(ValueError,evaluate,s,self.h,self.o)
    def test_roster_omission(self):self.s['roster'].pop();self.assertRaises(ValueError,freeze,self.s)
    def test_target_drift(self):self.s['roster'][0]['target']='B';self.assertRaises(ValueError,self.runx)
    def test_lineage_overlap(self):self.s['holdout'][0]['run_ids']=self.s['calibration'][0]['run_ids'];self.assertRaises(ValueError,freeze,self.s)
    def test_lineage_unknown(self):self.s['holdout'][0]['rights']='unknown';self.assertRaises(ValueError,freeze,self.s)
    def test_domain(self):self.s['holdout'][0]['domain']='single_cell_pseudobulk';self.assertRaises(ValueError,freeze,self.s)
    def test_duplicate_outcome(self):self.o.append(self.o[0]);self.assertRaises(ValueError,self.runx)
    def test_extra_outcome(self):self.o.append(dict(case_id='case0',by_method={}));self.assertRaises(ValueError,self.runx)
    def test_unknown_method(self):self.o[0]['by_method']['extra']={};self.assertRaises(ValueError,self.runx)
    def test_incomplete_null(self):del self.o[2]['by_method']['product']['C'];self.assertRaises(ValueError,self.runx)
    def test_null_range(self):self.o[2]['by_method']['product']['A']=1.1;self.assertRaises(ValueError,self.runx)
    def test_no_outcomes(self):
        self.o=[];r=self.runx();self.assertEqual(len(r['missing_method_outcomes']),8);self.assertEqual(r['paired']['study_macro_delta_mrr'],0);self.assertEqual(r['null_by_method']['product']['study_any_positive_bounds'],[0,1])
    def test_repeat(self):self.assertEqual(self.runx(),self.runx())
    def test_empty_score(self):self.o[0]['by_method']['product']={};self.assertIn(dict(case_id='case1',method='product',reason='EMPTY_SCORE'),self.runx()['missing_method_outcomes'])
    def test_score_wrong_universe(self):self.o[0]['by_method']['product']['Z']=1;self.assertRaises(ValueError,self.runx)
if __name__=='__main__':unittest.main()
