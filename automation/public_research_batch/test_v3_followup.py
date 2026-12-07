import csv, json, tempfile, unittest
from pathlib import Path
import numpy as np
from engine import Blocked
from followup import registry, panels, ranked, sensitivity, numeric_counts, bulk_stats, collect, digest, allowed

class FollowupTests(unittest.TestCase):
    def test_registry(self): self.assertEqual(len(registry()),26)
    def test_allowed(self):
        self.assertTrue(allowed('https://www.ebi.ac.uk/europepmc/webservices/rest/PMC123/fullTextXML'))
        self.assertFalse(allowed('https://www.ebi.ac.uk.evil.example/europepmc/webservices/rest/PMC123/fullTextXML'))
        self.assertFalse(allowed('http://www.ebi.ac.uk/europepmc/webservices/rest/PMC123/fullTextXML'))
    def test_panel_missing(self):
        x=panels({'g':{'mean_difference':1,'dz':.5,'p':.01,'fdr':.04}},{'g':'A'},['A','B']);self.assertEqual([r['status'] for r in x],['measured','unmapped_or_unmeasured']);self.assertIsNone(x[1]['p'])
    def test_thresholds(self):
        x=sensitivity({'a':{'mean_difference':.6,'fdr':.01},'b':{'mean_difference':-1.5,'fdr':.001}});self.assertEqual(len(x),12);self.assertEqual([r['total'] for r in x if r['fdr_cutoff']==.05],[2,2,2,1])
    def test_ranked(self):
        rows={str(i):{'dz':float(i)} for i in range(40)};m={k:'G'+k for k in rows};x=ranked(rows,m,{'R-HSA-1':('high',{f'G{i}' for i in range(30,40)})});self.assertEqual(x[0]['rank_biserial'],1)
    def test_integer_table(self):
        raw=('gene\tGSM1\tGSM2\n'+'\n'.join(f'G{i}\t{i}\t{i+1}' for i in range(100))).encode();h,g,x=numeric_counts(raw);self.assertEqual(x.shape,(100,2));self.assertEqual(h,['GSM1','GSM2'])
    def test_reject_float_counts(self):
        with self.assertRaises(Blocked):numeric_counts(b'gene\tA\nG1\t1.2\n')
    def test_duplicate_gene(self):
        with self.assertRaises(Blocked):numeric_counts(b'gene\tA\nG1\t1\nG1\t2\n')
    def test_bulk_statistics(self):
        rng=np.random.default_rng(1);x=rng.poisson(50,(400,6));x[:20,3:]*=5
        with tempfile.TemporaryDirectory() as d:
            r=bulk_stats([f'G{i}' for i in range(400)],x,[(str(i%3),'A' if i<3 else 'B') for i in range(6)],False,Path(d));self.assertEqual(r['samples'],6);self.assertGreater(r['tested_genes'],100);self.assertGreater(r['fdr_lt_05'],0)
    def test_missing_duplicate_artifacts(self):
        t={'id':'x','kind':'markers'};r={'id':'x','kind':'markers','status':'completed','evidence_tier':'exploratory','task_sha256':digest(json.dumps(t,sort_keys=True,separators=(',',':')).encode())}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'a').mkdir();(p/'a'/'result.json').write_text(json.dumps(r));o=p/'out';self.assertEqual(collect([t],p,o)['status_counts'],{'completed':1});(p/'b').mkdir();(p/'b'/'result.json').write_text(json.dumps(r));self.assertEqual(collect([t],p,o)['status_counts'],{'missing_or_invalid':1})
if __name__=='__main__':unittest.main()
