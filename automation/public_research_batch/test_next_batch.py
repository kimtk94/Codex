import csv,json,math,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from scipy.stats import nct
import next_batch as x
from engine import Blocked
from advance import task_hash

class NextBatchTests(unittest.TestCase):
    def test_registry_groups(self):
        ts=x.registry();self.assertEqual(len(ts),47);self.assertEqual(len({t['id'] for t in ts}),47)
        self.assertEqual({g:sum(x.group(t)==g for t in ts) for g in ('reuse','salt','network','dependent')},{'reuse':9,'salt':14,'network':22,'dependent':2})
    def test_ci_inversion(self):
        for n in (16,45):
            for d in (0,.3,1.2,2.5):
                lo,hi=x.effect_ci(d,n)
                self.assertLess(lo,d);self.assertGreater(hi,d)
                self.assertAlmostEqual(nct.cdf(d*math.sqrt(n),n-1,lo*math.sqrt(n)),.975,places=5)
                self.assertAlmostEqual(nct.cdf(d*math.sqrt(n),n-1,hi*math.sqrt(n)),.025,places=5)
                self.assertAlmostEqual(x.effect_ci(-d,n)[0],-hi,places=8)
    def test_bad_effect(self):
        with self.assertRaises(Blocked):x.effect_ci(float('nan'),16)
    def test_salt_design(self):
        self.assertEqual(x.SALT_TASKS['GSM8875821'],('intestine','HS','Small intestine laminaproria - HS1'))
        self.assertEqual(x.SALT_TASKS['GSM8875828'],('intestine','NS','Small intestine laminaproria - NS4'))
        self.assertEqual(x.SALT_TASKS['GSM8875834'],('pbmc','NS','PBMC - NS3'))
    def test_salt_title_mismatch_stops(self):
        with patch.object(x,'fetch',return_value=b'!Sample_title = mismatched') as f:
            with self.assertRaises(Blocked):x.salt({'accession':'GSM8875821'})
            self.assertEqual(f.call_count,1)
    def test_salt_missing_does_not_become_zero(self):
        t={'id':'salt-pbmc-diet-descriptive','kind':'salt_group','tissue':'pbmc'}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=next(z for z in x.registry() if z['id']=='gsm8875829-salt-qc');a=p/'salt'/('v6-result-'+s['id']);a.mkdir(parents=True)
            m={'accession':s['accession'],'diet':'HS','tissue':'pbmc','barcodes':10,'total_counts':100,'candidates':{'Il6r':{'status':'observed','detected_barcodes':3,'total_counts':5,'detection_fraction':.3}}}
            (a/'result.json').write_text(json.dumps({'task_sha256':task_hash(s),'status':'completed','metrics':m}));out=p/'out';out.mkdir();r,status=x.salt_group(t,p,out)
            self.assertEqual(status,'partial');self.assertEqual(len(r['missing_libraries']),5);self.assertIsNone(next(v for v in r['summary'] if v['gene']=='Il6r' and v['diet']=='NS')['median_detection'])
    def test_whitelist(self):
        self.assertTrue(x.allowed('https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID=PXD000001&outputMode=XML'))
        self.assertFalse(x.allowed('https://evil.test/cgi/GetDataset?ID=PXD000001&outputMode=XML'))
        self.assertFalse(x.allowed('http://rest.uniprot.org/uniprotkb/search?query=foo'))
    def test_px_identity(self):
        raw=b'<ProteomeXchangeDataset><DatasetIdentifier><cvParam value="PXD000001"/></DatasetIdentifier><DatasetSummary title="A test dataset"/><DatasetFileList><DatasetFile name="test.tsv"/></DatasetFileList></ProteomeXchangeDataset>'
        r=x.px_parse(raw,'PXD000001');self.assertEqual(r['listed_files'],1)
        with self.assertRaises(Blocked):x.px_parse(raw,'PXD000002')
        with self.assertRaises(Blocked):x.px_parse(b'<!DOCTYPE x><ProteomeXchangeDataset/>','PXD000001')
    def test_protein_map_unique_only(self):
        raw=b'Entry\tGene Names (primary)\nP12345\tAURKB\nP12346\tCOL1A1\nP12347\tCOL1A1\n'
        with patch.object(x,'public_get',return_value=(raw,{})):rows,_=x.protein_map(['AURKB','COL1A1','DBH'])
        self.assertEqual([r['status'] for r in rows],['unique','ambiguous','missing'])
    def test_protein_pagination_blocked(self):
        with patch.object(x,'public_get',return_value=(b'Entry\tGene Names (primary)\n',{'Link':'next'})):
            with self.assertRaises(Blocked):x.protein_map(['AURKB'])
    def test_pinned_parent(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);a=p/'v5'/'collected'/'v5-result-brm-paired-conjunction';a.mkdir(parents=True);s=next(t for t in x.v5.registry() if t['id']=='brm-paired-conjunction');(a/'result.json').write_text(json.dumps({'status':'completed','task_sha256':task_hash(s),'metrics':{'common_genes':10588}}));(a/'cross_cohort.csv').write_text('bogus')
            with self.assertRaises(Blocked):x.load_cross(p)
if __name__=='__main__':unittest.main()
