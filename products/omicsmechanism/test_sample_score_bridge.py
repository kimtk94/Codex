import unittest
import copy
from fractions import Fraction
from itertools import combinations
from sample_score_bridge import pin,run
from test_score_provenance import config


def fixture():
    c=config();m={};x={}
    for row in c['benchmark']['holdout']:
        k=row['case_id']; ids=[k+'s'+str(i) for i in range(6)];units=[k+'u'+str(i) for i in range(6)]
        row.update(sample_ids=ids,control_sample_ids=ids[:3],unit_ids=units)
        genes=['A','B','C','X','Y']
        m[k]=dict(data_class='synthetic',species='Homo sapiens',namespace='HGNC_symbol',scale='normalized_log_expression',genes=genes,samples=[dict(id=s,subject=u,group='C' if i<3 else 'T') for i,(s,u) in enumerate(zip(ids,units))],design='independent',assignment='randomized',numerator='T',denominator='C')
        x[k]=dict(gene_ids=genes[:],sample_ids=ids[:],expression=[[0,1,2,-100,-99,-98],[0,1,2,2,3,4],[0,1,2,1,2,3],[0,1,2,-4,-3,-2],[0,1,2,6,7,8]])
        if k in ("case3","case4"):x[k]["expression"]=[[0,1,2,0,1,2] for _ in genes]
    return c,m,x


class Test(unittest.TestCase):
    def setUp(self):self.c,self.m,self.x=fixture();self.h=pin(self.c,self.m)
    def go(self):return run(self.c,self.m,self.h,self.x)
    def test_known(self):
        r=self.go()['outcomes'][0]['by_method'];self.assertEqual(r['signed_mean'],{'A':-8/3,'B':5});self.assertEqual(r['unsigned_mean'],{'A':4/3,'B':1});self.assertEqual(r['self_expression']['A'],-100)
    def test_target_invariant(self):
        a=self.go()['rows'][0]['methods'];self.x['case1']['expression'][0]=[1e50]*6;b=self.go()['rows'][0]['methods'];self.assertEqual(a['signed_mean'],b['signed_mean']);self.assertEqual(a['unsigned_mean'],b['unsigned_mean']);self.assertNotEqual(a['self_expression'],b['self_expression'])
    def test_partial_null(self):
        r=self.go();self.assertIsNone(r['outcomes'][2]['by_method']['signed_mean']);self.assertEqual(r['benchmark']['null_by_method']['signed_mean']['contrast_any_positive_bounds'],[0,1]);self.assertIsNotNone(r['outcomes'][2]['by_method']['self_expression'])
    def test_full_null(self):
        self.c['prior']['regulons']['C']=[dict(gene='X',sign=1,edge_id='new1'),dict(gene='Y',sign=-1,edge_id='new2')];self.h=pin(self.c,self.m);r=self.go();self.assertEqual(set(r['outcomes'][2]['by_method']['signed_mean']),{'A','B','C'})
    def test_order(self):self.x['case1']['sample_ids'].reverse();self.assertRaises(ValueError,self.go)
    def test_gene_order(self):self.x['case1']['gene_ids'].reverse();self.assertRaises(ValueError,self.go)
    def test_metadata_drift(self):self.m['case1']['samples'][0]['group']='T';self.assertRaises(ValueError,self.go)
    def test_control_lineage(self):self.c['benchmark']['holdout'][0]['control_sample_ids']=['case1s3'];self.assertRaises(ValueError,pin,self.c,self.m)
    def test_unit_lineage(self):self.c['benchmark']['holdout'][0]['unit_ids']=['wrong'];self.assertRaises(ValueError,pin,self.c,self.m)
    def test_repeated_unit(self):self.m['case1']['samples'][1]['subject']=self.m['case1']['samples'][0]['subject'];self.assertRaises(ValueError,pin,self.c,self.m)
    def test_missing_case(self):del self.x['case1'];self.assertEqual(self.go()['benchmark']['observed_cases'],3)
    def test_no_auth(self):self.assertTrue(all(self.go()[k] is False for k in ('scientific_validation_authorized','external_acquisition_authorized','causal_inference_authorized')))
    def test_oracle(self):
        z=self.go()['rows'][0]['methods']['signed_mean']['exact'];a=self.x['case1']['expression'];n=6;v=[Fraction(a[1][j]+a[3][j]-a[4][j],3) for j in range(n)]
        def stat(t):return sum(v[i] for i in t)/3-sum(v[i] for i in range(n) if i not in t)/3
        obs=stat((3,4,5));p=sum(abs(stat(t))>=abs(obs) for t in combinations(range(n),3))/20
        row=next(r for r in z['rows'] if r['regulator']=='A');self.assertEqual(row['effect'],float(obs));self.assertEqual(row['p'],p)
    def test_paired(self):
        k="case1"; m=self.m[k];m["design"]="paired"
        units=["p0","p1","p2"];self.c["benchmark"]["holdout"][0]["unit_ids"]=units
        for i,s in enumerate(m["samples"]):s["subject"]=units[i%3]
        self.h=pin(self.c,self.m);z=self.go()["rows"][0]["methods"]["signed_mean"]["exact"];self.assertEqual(z["allocations"],8);self.assertEqual(z["rows"][0]["p"],.25)
    def test_blocked(self):
        k="case1";m=self.m[k];m["design"]="blocked"
        for i,s in enumerate(m["samples"]):s["block"]="b0" if i in (0,1,3) else "b1"
        self.h=pin(self.c,self.m);z=self.go()["rows"][0]["methods"]["signed_mean"]["exact"];self.assertEqual(z["allocations"],9)
        a=self.x[k]["expression"];v=[Fraction(a[1][j]+a[3][j]-a[4][j],3) for j in range(6)]
        def stat(t,u):return (sum(v[i] for i in t)/len(t)-sum(v[i] for i in (0,1,3) if i not in t)/(3-len(t))+sum(v[i] for i in u)/len(u)-sum(v[i] for i in (2,4,5) if i not in u)/(3-len(u)))/2
        obs=stat((3,),(4,5));p=sum(abs(stat(t,u))>=abs(obs) for t in combinations((0,1,3),1) for u in combinations((2,4,5),2))/9
        self.assertEqual(z["rows"][0]["effect"],float(obs));self.assertEqual(z["rows"][0]["p"],p)
    def test_repeat(self):self.assertEqual(self.go(),self.go())
if __name__=='__main__':unittest.main()
