import json,tempfile,unittest,hashlib
from pathlib import Path
from broaden import registry,holm,signrow,correct,external_parse,design_audit,reuse,Blocked

class BroadenTests(unittest.TestCase):
    def test_registry(self):
        ts=registry();self.assertEqual(len(ts),50);self.assertEqual(sum(t['kind']=='cohort' for t in ts),40);self.assertEqual(sum(t['kind']=='rank' for t in ts),8)
    def test_holm(self):self.assertEqual(holm([.01,.04,.03]),[.03,.06,.06])
    def test_sign(self):self.assertAlmostEqual(signrow(10,0,10)['sign_test_p'],.001953125)
    def test_ties(self):self.assertEqual(signrow(0,0,6)['sign_test_p'],1.);self.assertEqual(signrow(2,2,6)['ties'],2)
    def test_invalid_counts(self):
        with self.assertRaises(Blocked):signrow(7,1,6)
    def test_incomplete_external(self):
        with self.assertRaises(Blocked):external_parse(b'Index\tSample\tCell_type\n',{'KUL01-T'})
    def test_design(self):
        raw=b'^SERIES = GSE1\n!Series_geo_accession = GSE1\n!Series_title = Test\n!Series_sample_id = GSM1\n!Series_supplementary_file = https://ftp.ncbi.nlm.nih.gov/test/counts.tsv.gz\n^SAMPLE = GSM1\n!Sample_title = Tissue\n!Sample_characteristics_ch1 = patient: p1\n!Sample_characteristics_ch1 = condition: tumor\n!Sample_platform_id = GPL1\n!Sample_organism_ch1 = Homo sapiens\n'
        m=design_audit(raw,'GSE1');self.assertEqual(m['donor_key_coverage'],{'patient':1});self.assertEqual(m['condition_key_coverage'],{'condition':1});self.assertEqual(m['processed_filename_candidates'],['counts.tsv.gz']);self.assertFalse(m['quantitative_access_authorized']);self.assertNotIn('p1',json.dumps(m))
    def test_missing_samples(self):
        with self.assertRaises(Blocked):design_audit(b'^SERIES = GSE1\n!Series_title = Test\n!Series_sample_id = GSM1\n','GSE1')
    def test_reuse_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'crc-prior').mkdir();(p/'crc-prior'/'result.json').write_text('{}')
            with self.assertRaises(Blocked):reuse({'prior_sha256':'0'*64},p,p)
