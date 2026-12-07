import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import engine as e

class EngineTests(unittest.TestCase):
    def test_registry(self):
        tasks=e.load_registry(e.ROOT/'registry.json')
        self.assertEqual(len(tasks),40)
        self.assertEqual(len({x['id'] for x in tasks}),40)
    def test_safe_url(self):
        for url in ['http://www.ncbi.nlm.nih.gov/','https://evil.example/','https://www.ncbi.nlm.nih.gov@evil.example/','https://www.ncbi.nlm.nih.gov:8443/']:
            with self.assertRaises(e.Blocked): e.validate_url(url)
        self.assertEqual(e.validate_url('https://ftp.ncbi.nlm.nih.gov/a'),'https://ftp.ncbi.nlm.nih.gov/a')
    def test_pair_decoding(self):
        t={'GSM1':'BM12','GSM2':'BP12','GSM3':'1M_RCS','GSM4':'1P_RCS','GSM5':'MAYO_BM_1','GSM6':'MAYO_BP_1'}
        self.assertEqual(len(e.pair_samples(t,list(t),3)),3)
        with self.assertRaises(e.Blocked): e.pair_samples(t,list(t)[:-1],3)
        with self.assertRaises(e.Blocked): e.pair_samples(dict(t,GSM2='BM12'),list(t),3)
    def test_soft(self):
        raw=b'^SERIES = GSE1\n!Series_geo_accession = GSE1\n!Series_title = Demo\n!Series_sample_id = GSM1\n!Series_sample_id = GSM2\n!Series_supplementary_file = ftp://ftp.ncbi.nlm.nih.gov/a.xlsx\n^SAMPLE = GSM1\n!Sample_title = BM1\n^SAMPLE = GSM2\n!Sample_title = BP1\n'
        m=e.parse_soft(raw,'GSE1'); self.assertEqual(m['sample_count'],2); self.assertEqual(m['supplementary_files'],['a.xlsx']); self.assertEqual(len(e.pair_samples(m['titles'],m['sample_ids'],1)),1)
        with self.assertRaises(e.Blocked):e.parse_soft(raw,'GSE2')
    def test_bh(self):
        expected=[.04,.16/3,.16/3,.2]
        for a,b in zip(e.bh([.01,.04,.03,.2]),expected): self.assertAlmostEqual(a,b)
    def test_wilson(self):
        r=e.wilson(7,17); self.assertAlmostEqual(r['proportion'],7/17); self.assertLess(r['ci95_low'],r['proportion']); self.assertGreater(r['ci95_high'],r['proportion'])
        self.assertAlmostEqual(e.wilson(0,20)['ci95_low'],0)
    def test_carrier_minimum(self):
        from scipy.stats import binom
        n=e.carrier_size(10,.01,.9); self.assertGreaterEqual(binom.sf(9,n,.01),.9); self.assertLess(binom.sf(9,n-1,.01),.9)
    def test_run_and_summary(self):
        tasks=[{'id':'fixture-a','kind':'wilson','source':'https://example.org/paper','counts':[{'label':'test','k':1,'n':3}]},{'id':'fixture-b','kind':'geo','source':'https://www.ncbi.nlm.nih.gov/geo/','accession':'GSE1'}]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); r=e.run_task(tasks[0],root/'results'/'a'); self.assertEqual(r['status'],'completed'); self.assertEqual(r['checkpoints']['CP01']['status'],'not_run')
            s=e.summarize(tasks,root/'results',root/'summary'); self.assertEqual(s['valid_results'],1); self.assertEqual(s['retry_task_ids'],['fixture-b']); self.assertEqual(sum(s['checkpoint_counts'].values()),24)
            with patch.object(e,'fetch',side_effect=e.Blocked('network unavailable')): r=e.run_task(tasks[1],root/'results'/'b')
            self.assertEqual(r['status'],'blocked'); self.assertEqual(r['evidence_tier'],'none')
            s=e.summarize(tasks,root/'results',root/'summary'); self.assertEqual(s['valid_results'],2); self.assertEqual(s['retry_task_ids'],['fixture-b'])
    def test_matrix(self):
        from openpyxl import Workbook
        w=Workbook(); s=w.active;s.append(['gene','BP1','BM1','BP2','BM2','BP3','BM3']);s.append(['G1',1,2,2,4,3,6]);s.append(['G2',3,2,5,2,7,2]);b=io.BytesIO();w.save(b)
        pairs=[{'P':('GSM'+str(i),'BP'+str(i)),'M':('GSM'+str(i+3),'BM'+str(i))} for i in range(1,4)]
        with tempfile.TemporaryDirectory() as tmp:
            r=e.analyze_matrix(b.getvalue(),pairs,2,Path(tmp),['G1']); self.assertEqual(r['matched_pairs'],3); self.assertEqual(r['tested_genes'],2); self.assertAlmostEqual(r['candidates']['G1']['mean_difference'],2)
            self.assertTrue((Path(tmp)/'gene_statistics.csv').exists())
            with self.assertRaises(e.Blocked):e.analyze_matrix(b.getvalue(),pairs,3,Path(tmp),['G1'])
    def test_bibliographic_verification(self):
        task={'id':'pmid-1','kind':'pubmed','source':'https://pubmed.ncbi.nlm.nih.gov/1/','pmid':'1'}
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(e,'fetch',return_value=json.dumps({'result':{'1':{'uid':'1','title':'Fixture','pubdate':'2020'}}}).encode()):
                r=e.run_task(task,Path(tmp));self.assertEqual(r['status'],'completed');self.assertEqual(r['evidence_tier'],'bibliographic_metadata')
            with patch.object(e,'fetch',return_value=b'{"result":{}}'):
                r=e.run_task(task,Path(tmp));self.assertEqual(r['status'],'blocked')
if __name__=='__main__': unittest.main()
