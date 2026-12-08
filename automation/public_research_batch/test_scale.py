import gzip,io,json,tempfile,unittest
from pathlib import Path
import numpy as np
from scipy.sparse import coo_matrix
from scipy.io import mmwrite
import scale
from engine import Blocked
class ScaleTests(unittest.TestCase):
    def test_registry(self):
        r=scale.registry();self.assertEqual(len(r),54);self.assertEqual(sum(t['kind']=='matrix' for t in r),27);self.assertEqual(sum(t['kind']=='group' for t in r),4)
    def test_depth_baseline(self):
        a=np.array([1,1,0,0]*25);b=a.copy();d=np.ones(100,dtype=int);r=scale.pair_depth(a,b,d);self.assertEqual(r['both_detected'],50);self.assertAlmostEqual(r['expected_depth_stratified'],25);self.assertAlmostEqual(r['depth_ratio'],2)
    def test_depth_confounding(self):
        a=np.array([0]*50+[1]*50);b=a.copy();d=np.array([10]*50+[100]*50);r=scale.pair_depth(a,b,d);self.assertAlmostEqual(r['depth_ratio'],1);self.assertAlmostEqual(r['expected_unstratified'],25)
    def test_sparse(self):
        r=scale.pair_depth(np.array([1,0,0]),np.array([1,1,0]),np.array([2,1,1]));self.assertEqual(r['status'],'sparse_signal');self.assertIsNone(r['depth_ratio'])
    def test_zero_barcode(self):
        r=scale.pair_depth(np.array([0,1,1]),np.array([0,1,0]),np.array([0,2,1]));self.assertEqual(r['eligible_barcodes'],2)
    def test_invalid_matrix(self):
        bad={'features.tsv.gz':gzip.compress(b'id1\tA\n'),'barcodes.tsv.gz':gzip.compress(b'bc\n'),'matrix.mtx.gz':gzip.compress(b'%%MatrixMarket matrix coordinate integer general\n1 1 2\n1 1 1\n1 1 2\n')};self.assertRaises(Blocked,scale.load_matrix,bad)
    def test_matrix(self):
        p={'features.tsv.gz':gzip.compress(b'id1\tA\nid2\tB\n'),'barcodes.tsv.gz':gzip.compress(b'a\nb\n'),'matrix.mtx.gz':gzip.compress(b'%%MatrixMarket matrix coordinate integer general\n2 2 2\n1 1 1\n2 2 2\n')};f,m=scale.load_matrix(p);self.assertEqual(m.sum(),3)
    def test_allowlist(self):
        self.assertTrue(scale.api_allowed('https://www.ebi.ac.uk/pride/ws/archive/v2/projects/PXD073600'));self.assertFalse(scale.api_allowed('https://www.ebi.ac.uk.evil/pride/ws/archive/v2/projects/PXD073600'));self.assertFalse(scale.api_allowed('https://www.ebi.ac.uk/pride/ws/archive/v2/files/PXD073600'))
    def test_mixed_csv(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.csv';scale.write_rows(p,[{'a':1},{'a':2,'b':3}]);self.assertEqual(p.read_text().splitlines()[0],'a,b')
    def test_source_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'v4/collected/v4-result-x/result.json';p.parent.mkdir(parents=True);p.write_text('{}');self.assertRaises(Blocked,scale.load_prior,{'version':4,'id':'x','sha256':'0'*64},Path(d))
    def test_crc_fail_closed(self):
        self.assertRaises(Blocked,scale.crc_parse,b'bad\tannotation\n',set())
if __name__=='__main__':unittest.main()
