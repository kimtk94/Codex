import csv
import gzip
import io
import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import engine as e
import ledger as l
import matrix_qc as m

class V2Tests(unittest.TestCase):
    def test_reviewed_manifest(self):
        with (e.ROOT/'gse184869_public_pairs.csv').open(newline='') as f: rows=list(csv.DictReader(f))
        ids=[r[k] for r in rows for k in ('primary_GSM','metastatic_GSM')]
        pairs,h=e.reviewed_public_pairs(ids);self.assertEqual(len(pairs),45);self.assertEqual(len(h),64)
        with self.assertRaises(e.Blocked): e.reviewed_public_pairs(ids[:-1])
        with self.assertRaises(e.Blocked): e.reviewed_public_pairs(ids[:-1]+['GSM999999999'])
    def fixture(self):
        return {k:gzip.compress(v) for k,v in {'features.tsv.gz':b'ENSG1\tH19\tGene Expression\nENSG2\tVGLL1\tGene Expression\n','barcodes.tsv.gz':b'A\nB\nC\n','matrix.mtx.gz':b'%%MatrixMarket matrix coordinate integer general\n%fixture\n2 3 3\n1 1 2\n1 3 4\n2 2 3\n'}.items()}
    def test_matrix_qc(self):
        q=m.qc_10x(self.fixture(),['H19','VGLL1','NONE'],e.require);self.assertEqual(q['barcodes'],3);self.assertEqual(q['total_counts'],9);self.assertEqual(q['candidates']['H19']['detected_barcodes'],2);self.assertAlmostEqual(q['candidates']['H19']['detection_fraction'],2/3);self.assertEqual(q['candidates']['NONE']['status'],'missing')
    def test_duplicate_count_entries(self):
        f=self.fixture();f['matrix.mtx.gz']=gzip.compress(b'%%MatrixMarket matrix coordinate integer general\n2 3 2\n1 1 1\n1 1 2\n')
        with self.assertRaises(e.Blocked): m.qc_10x(f,['H19'],e.require)
    def test_sample_identity(self):
        raw=b'!Sample_geo_accession = GSM1\n!Sample_series_id = GSE1\n!Sample_supplementary_file = ftp://ftp.ncbi.nlm.nih.gov/geo/samples/GSMnnn/GSM1/suppl/GSM1_matrix.mtx.gz\n'
        self.assertTrue(m.sample_files(raw,'GSM1','GSE1',e.require)['GSM1_matrix.mtx.gz'].startswith('https://'))
        with self.assertRaises(e.Blocked):m.sample_files(raw,'GSM1','GSE2',e.require)
    def tar(self,files):
        out=io.BytesIO()
        with tarfile.open(fileobj=out,mode='w:gz') as t:
            for name,raw in files.items():
                i=tarfile.TarInfo(name);i.size=len(raw);t.addfile(i,io.BytesIO(raw))
        return out.getvalue()
    def test_spatial_archive(self):
        parts=self.fixture();raw=self.tar({'outs/filtered_feature_bc_matrix/'+k:v for k,v in parts.items()});self.assertEqual(m.unpack_spatial(raw,e.require),parts)
        with self.assertRaises(e.Blocked):m.unpack_spatial(self.tar({'../bad':b'a'}),e.require)
    def test_ledger_reuse_and_current_supersede(self):
        tasks=e.load_registry(e.ROOT/'registry.json'); w=[t for t in tasks if t['kind']=='wilson'][:2]
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a=e.run_task(w[0],root/'a');b=e.run_task(w[1],root/'b');self.assertEqual(l.select(w,{a['id']:a}),[w[1]])
            s=l.merge(w,{a['id']:a},{b['id']:b},root/'ledger','111','222');self.assertEqual(s['status_counts'],{'completed':2});self.assertEqual(s['reuse_counts'],{'reused':1,'current':1});self.assertEqual(s['retry_task_ids'],[])
            s=l.merge(w,{a['id']:a,b['id']:b},{a['id']:{'id':a['id'],'status':'missing_or_invalid'}},root/'ledger2');self.assertEqual(s['retry_task_ids'],[a['id']]);self.assertEqual(s['valid_results'],1)
            changed=dict(w[0],source='https://example.org/changed');self.assertFalse(l.valid(a,changed));self.assertEqual(l.select([changed],{a['id']:a}),[changed])
    def test_ledger_duplicate_and_false_success(self):
        t=next(t for t in e.load_registry(e.ROOT/'registry.json') if t['kind']=='wilson')
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);r=e.run_task(t,root/'r');r['checkpoints']['CP11']['status']='blocked';self.assertFalse(l.valid(r,t));p=root/'duplicate.json';p.write_text(json.dumps({'results':[r,r]}));
            with self.assertRaises(e.Blocked):l.read_summary(p)
    def test_retry_policy(self):
        task={'id':'geo-test','kind':'geo','source':'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSE1','accession':'GSE1'}
        with tempfile.TemporaryDirectory() as d:
            with patch.object(e,'fetch',side_effect=e.Blocked('network unavailable (URLError)')):
                row=e.run_task(task,Path(d));self.assertEqual(l.retry_class(row,task),'transient_network');self.assertEqual(l.select([task],{task['id']:row}),[task])
            with patch.object(e,'fetch',side_effect=e.Blocked('matrix format mismatch')):
                row=e.run_task(task,Path(d));self.assertEqual(l.retry_class(row,task),'manual_review');self.assertEqual(l.select([task],{task['id']:row}),[]);self.assertEqual(l.select([task],{task['id']:row},[task['id']]),[task])
                changed=dict(task,revision=2);self.assertEqual(l.select([changed],{task['id']:row}),[changed])
    def test_new_sample_adapter_offline(self):
        task={'id':'fixture-sample','kind':'geo_sample_qc','source':'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc=GSM1','accession':'GSM1','series':'GSE1','mode':'spatial','genes':['H19']}
        meta=b'!Sample_geo_accession = GSM1\n!Sample_series_id = GSE1\n!Sample_supplementary_file = ftp://ftp.ncbi.nlm.nih.gov/geo/samples/GSMnnn/GSM1/suppl/GSM1_test_processed.tar.gz\n'
        archive=self.tar({'filtered_feature_bc_matrix/'+k:v for k,v in self.fixture().items()})
        with tempfile.TemporaryDirectory() as d,patch.object(e,'fetch',side_effect=[meta,archive]):
            r=e.run_task(task,Path(d));self.assertEqual(r['status'],'completed');self.assertEqual(r['evidence_tier'],'processed_matrix_qc');self.assertEqual(r['metrics']['barcodes'],3);self.assertEqual(r['checkpoints']['CP08']['status'],'not_run')

if __name__=='__main__':unittest.main()
