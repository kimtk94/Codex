import csv,io,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from engine import Blocked
import advance as a

class AdvanceTests(unittest.TestCase):
    def matrix(self,paired=True,duplicate=False,drop_pair=False):
        accession='GSE125989' if paired else 'GSE43837';p,n,_=a.ARRAY[accession];ids=[f'GSM{i+1}' for i in range(n)]
        if paired:titles=[f'EA1690_{i+1:02}: primary breast cancer' if i<16 else f'EA1690_{i+1:02}: brain metastases' for i in range(n)]
        else:titles=[f'breast_primary_{i}' if i<19 else f'brain_met_{i}' for i in range(n)]
        pairs=[f'paired sample: {i%16+1}' for i in range(n)]
        if drop_pair:pairs[-1]=''
        buf=io.StringIO();w=csv.writer(buf,delimiter='\t',lineterminator='\n');w.writerow(['!Series_geo_accession',accession]);w.writerow(['!Sample_geo_accession',*ids]);w.writerow(['!Sample_platform_id',*[p]*n]);w.writerow(['!Sample_title',*titles]);w.writerow(['!Sample_data_processing',*(['MAS5 log2' if paired else 'MAS5.0']*n)]);
        if paired:w.writerow(['!Sample_characteristics_ch1',*pairs])
        w.writerow(['!series_matrix_table_begin']);w.writerow(['ID_REF',*ids]);
        for i in range(10000):w.writerow(['p0' if duplicate and i==1 else f'p{i}',*[j+2 for j in range(n)]])
        w.writerow(['!series_matrix_table_end']);return buf.getvalue().encode(),accession
    def test_paired_metadata(self):
        raw,acc=self.matrix();_,x,g,p=a.parse_series_matrix(raw,acc);self.assertTrue(p);self.assertEqual(len(g[0]),16);self.assertEqual(x[0,g[1][0]]-x[0,g[0][0]],16)
    def test_no_pair_guess(self):
        raw,acc=self.matrix(drop_pair=True)
        with self.assertRaises(Blocked):a.parse_series_matrix(raw,acc)
    def test_duplicate_probe(self):
        raw,acc=self.matrix(duplicate=True)
        with self.assertRaises(Blocked):a.parse_series_matrix(raw,acc)
    def test_unpaired_log(self):
        raw,acc=self.matrix(False);_,x,g,p=a.parse_series_matrix(raw,acc);self.assertFalse(p);self.assertEqual(tuple(map(len,g)),(19,19));self.assertAlmostEqual(x[0,0],1)
    def test_platform(self):
        raw=('ID\tGene symbol\n'+'\n'.join(f'p{i}\tG{i}' for i in range(1100))+'\namb\tA /// B\np0\tOTHER\n').encode();m=a.parse_platform(raw);self.assertNotIn('amb',m);self.assertNotIn('p0',m)
    def test_collapse(self):
        rng=np.random.default_rng(5);probes=[f'p{i}' for i in range(1100)];m=rng.normal(size=(1100,12));m[:,6:]+=1;rows,n=a.collapse_and_test(probes,m,(list(range(6)),list(range(6,12))),True,{p:f'G{i}' for i,p in enumerate(probes)});self.assertEqual(n,1100);self.assertEqual(len(rows),1100);self.assertTrue(all(0<=r['fdr']<=1 for r in rows))
    def test_format_audit(self):
        d=a.format_profile(b'gene\tx\tx\nA\t1\t2\nA\t3.5\t-1\n');self.assertEqual(d['duplicate_header_fields'],1);self.assertEqual(d['duplicate_first_fields'],1);self.assertEqual(d['negative_fields'],1);self.assertEqual(d['noninteger_fields'],1)
    def test_registry(self):
        t=a.registry();self.assertEqual(len(t),44);self.assertEqual(sum(x['kind']=='array' for x in t),2);self.assertEqual(sum(x['kind']=='panel' for x in t),16);self.assertEqual(sum(x['kind']=='sparse' for x in t),13)
    def test_missing_and_stale(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);t={'id':'x','kind':'geo'};r=root/'results';r.mkdir();(r/'result.json').write_text(json.dumps({'id':'x','kind':'geo','status':'completed','task_sha256':'bad'}));c=a.collect([t],r,root/'out');self.assertEqual(c['missing_or_invalid'],1)
    def test_blocked_record(self):
        with tempfile.TemporaryDirectory() as d,patch.object(a,'geo_task',side_effect=Blocked('missing')):
            p=Path(d);r=a.run({'id':'x','kind':'geo','accession':'GSE1'},p,p/'out');self.assertEqual(r['status'],'blocked');self.assertTrue((p/'out'/'result.json').is_file())
