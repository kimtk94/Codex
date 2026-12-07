import csv,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import extension as x
from engine import Blocked

class ExtensionTests(unittest.TestCase):
    def test_registry(self):
        t=x.registry();self.assertEqual(len(t),43);self.assertEqual(sum(z['kind'] in x.REUSE for z in t),13);self.assertEqual(len({z['id'] for z in t}),43)
    def test_conjunction_direction_and_by(self):
        def r(d,p):return dict(delta=d,effect=d,p=p,fdr=p)
        rows=x.joint_rows({'A':r(1,.001),'B':r(-2,.001),'C':r(-1,.04),'D':r(1,.02)},{'A':r(2,.002),'B':r(1,.001),'C':r(-3,.05),'E':r(-1,.01)})
        self.assertEqual([z['symbol'] for z in rows],['A','B','C']);self.assertEqual(rows[0]['conjunction_p'],.002);self.assertEqual(rows[1]['conjunction_p'],1);self.assertAlmostEqual(rows[0]['conjunction_bh'],.006);self.assertGreater(rows[0]['conjunction_by'],rows[0]['conjunction_bh'])
    def test_count_duplicates_all_removed(self):
        raw='feature\tcount\n'+'\n'.join(f'g{i}\t{i}' for i in range(100))+'\ng0\t10\n';keys,data,n=x.parse_h460_count(raw.encode());self.assertEqual(len(keys),101);self.assertEqual(n,2);self.assertNotIn('g0',data);self.assertEqual(len(data),99)
    def test_count_reject_negative_and_ambiguous(self):
        raw='feature\tcount\n'+'\n'.join(f'g{i}\t{i}' for i in range(100))+'\ng0\t-1\n'
        with self.assertRaises(Blocked):x.parse_h460_count(raw.encode())
    def test_processed_table_qc(self):
        q=x.table_qc(b'metabolite\tA\tB\nM1\t1.0\tNA\nM2\t0\t2\n');self.assertEqual(q['features'],2);self.assertEqual(q['numeric_values'],3);self.assertEqual(q['missing_fraction'],.25)
    def test_processed_table_reject_duplicates_and_bad_values(self):
        for raw in [b'metabolite\tA\tB\nM1\t1\t2\nM1\t2\t3\n',b'metabolite\tA\tB\nM1\t1\tfoo\nM2\t2\t3\n',b'bad\tA\tB\nM1\t1\t2\nM2\t2\t3\n']:
            with self.assertRaises(Blocked):x.table_qc(raw)
    def test_metabolome_unknown_license_no_quant_download(self):
        raw=json.dumps({'study_id':'ST000001','study_title':'Example','license':'CC BY-NC 4.0','email':'private@example.test'}).encode()
        with patch.object(x,'get',return_value=raw) as get:
            r,status=x.metabolome({'accession':'ST000001','topic':'test'});self.assertEqual(status,'partial');self.assertEqual(get.call_count,1);self.assertNotIn('email',r);self.assertEqual(r['analysis_status'],'license_review_required')
    def test_metabolome_allowed_license_bounded_qc(self):
        raw=json.dumps({'study_id':'ST000001','study_title':'Example','license':'CC BY 4.0'}).encode();meta=b'{"0":{"metabolite_name":"M1"}}';table=b'metabolite\tS1\tS2\nM1\t2\t3\nM2\tNA\t5\n'
        with patch.object(x,'get',side_effect=[raw,meta,table]):r,status=x.metabolome({'accession':'ST000001','topic':'test'})
        self.assertEqual(status,'completed');self.assertEqual(r['features'],2);self.assertNotIn('S1',json.dumps(r));self.assertEqual(r['metabolite_records'],1)
    def test_proteome_whitelist(self):
        self.assertTrue(x.allowed('https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID=PXD000001'));self.assertFalse(x.allowed('http://proteomecentral.proteomexchange.org/cgi/GetDataset?ID=PXD000001'));self.assertFalse(x.allowed('https://example.com/rest/study/study_id/ST000001/summary'));self.assertFalse(x.allowed('https://www.metabolomicsworkbench.org/rest/study/study_id/ST000001/summary?secret=x'))
    def test_paper_metadata_no_contact_export(self):
        raw=b'<article><article-meta><article-id pub-id-type="pmc">1234</article-id></article-meta><sec sec-type="data-availability"><title>Data availability</title><p>GSE123 PXD000001 available on request. author@example.test</p></sec><supplementary-material><media href="table.xlsx"/></supplementary-material></article>'
        with patch.object(x,'get',return_value=raw):r=x.paper({'pmcid':'PMC1234'})
        self.assertEqual(r['explicit_accessions'],['GSE123','PXD000001']);self.assertEqual(r['supplementary_table_names'],['table.xlsx']);self.assertTrue(r['controlled_or_request_language']);self.assertNotIn('author@example.test',json.dumps(r))
    def test_aggregate_ratio(self):
        r=x.as_aggregate();self.assertEqual(len(r['proteins']),4);self.assertAlmostEqual(r['proteins'][0]['elisa_ratio_of_means'],30.35/20.22)
    def test_collect_reject_stale_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);t={'id':'abc','kind':'paper','pmcid':'PMC1'};a=p/'a';a.mkdir();(a/'result.json').write_text(json.dumps({'id':'abc','kind':'paper','task_sha256':'stale','status':'completed','evidence_tier':'test'}));c=x.collect([t],p,p/'summary');self.assertEqual(c['missing_or_invalid'],1)
            (a/'result.json').write_text(json.dumps({'id':'abc','kind':'paper','task_sha256':x.task_hash(t),'status':'completed','evidence_tier':'test'}));b=p/'b';b.mkdir();(b/'result.json').write_text((a/'result.json').read_text());c=x.collect([t],p,p/'summary');self.assertEqual(c['missing_or_invalid'],1)

if __name__=='__main__':unittest.main()
