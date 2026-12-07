import unittest
from engine import require, Blocked
from matrix_qc import sample_files, sample_html_files
from interpretation import marker_analysis, ora, MARKERS, hgnc_mapping, parse_reactome

class V3Tests(unittest.TestCase):
    def test_numbered_soft_links(self):
        text=b'!Sample_geo_accession = GSM7498811\n!Sample_series_id = GSE235315\n!Sample_supplementary_file_1 = ftp://ftp.ncbi.nlm.nih.gov/geo/samples/GSM7498nnn/GSM7498811/suppl/GSM7498811_test.tar.gz\n'
        self.assertEqual(len(sample_files(text,'GSM7498811','GSE235315',require)),1)
    def test_html_public_link(self):
        raw=b'<a href="/geo/download/?acc=GSM7498811&amp;format=file&amp;file=GSM7498811_test.tar.gz">download</a>'
        self.assertEqual(sample_html_files(raw,'GSM7498811',require),{'GSM7498811_test.tar.gz':'https://ftp.ncbi.nlm.nih.gov/geo/samples/GSM7498nnn/GSM7498811/suppl/GSM7498811_test.tar.gz'})
    def test_html_wrong_accession(self):
        with self.assertRaises(Blocked): sample_html_files(b'<a href="/geo/download/?acc=GSM7498812&amp;file=GSM7498811_test.tar.gz">x</a>','GSM7498811',require)
    def test_html_traversal(self):
        with self.assertRaises(Blocked): sample_html_files(b'<a href="/geo/download/?acc=GSM7498811&amp;file=GSM7498811_../test">x</a>','GSM7498811',require)
    def test_marker_mapping(self):
        rows={gid:{'gene_id':gid,'mean_difference':-1.,'dz':-.5,'p':.01,'fdr':.04,'pairs':45} for gid,_ in MARKERS.values()}
        result=marker_analysis(rows);self.assertEqual(len(result),6);self.assertTrue(all(r['ci95_low']<r['mean_difference']<r['ci95_high'] for r in result))
    def test_marker_missing(self):
        with self.assertRaises(Blocked): marker_analysis({})
    def test_directional_ora(self):
        rows={str(i):{'fdr':.01 if i<10 else .5,'mean_difference':1. if i<5 else -1.} for i in range(20)}
        mapping={k:'G'+k for k in rows};sets={'R-HSA-1':('a',{f'G{i}' for i in range(5)}),'R-HSA-2':('b',{f'G{i}' for i in range(5,10)})}
        out,m=ora(rows,mapping,sets,min_size=1,max_size=10); self.assertEqual(m['directional_tests'],4);self.assertEqual(out[0]['overlap'],5);self.assertEqual(out[1]['overlap'],5)
    def test_ora_coverage_gate(self):
        with self.assertRaises(Blocked): ora({'x':{'fdr':.01,'mean_difference':1}},{},{})
    def test_invalid_hgnc_schema(self):
        with self.assertRaises(Blocked): hgnc_mapping(b'bad\tcolumn\n1\t2\n')
    def test_invalid_gmt_archive(self):
        import io,zipfile
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('not.gmt','bad\tx\ty')
        with self.assertRaises(Blocked): parse_reactome(b.getvalue())
if __name__=='__main__': unittest.main()
