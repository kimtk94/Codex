import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from html.parser import HTMLParser
import report_portal as p

class Inspect(HTMLParser):
    def __init__(self): super().__init__();self.links=[];self.ids=[];self.regions=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        assert tag not in {'script','iframe','form','object','embed','input'}
        assert 'src' not in a and not any(x.startswith('on') for x in a)
        if 'href' in a:self.links.append(a['href'])
        if 'id' in a:self.ids.append(a['id'])
        if a.get('role')=='region':
            assert a.get('tabindex')=='0' and a.get('aria-label');self.regions+=1

class Tests(unittest.TestCase):
    def fixture(self,root):
        pins={}
        for name in p.PINS:
            d=root/name;d.mkdir();files={'report.html':b'original report','pinned_mrna_report.html':b'original legacy'}
            for k,v in files.items():(d/k).write_bytes(v)
            m={'gates':{'external_ingestion':'DENY','scientific_validation':'HOLD','legacy_competitive_calibration':'FAIL'},'output_sha256':{k:p.sha(v) for k,v in files.items()}}
            raw=json.dumps(m).encode();(d/'manifest.json').write_bytes(raw);pins[name]=(p.sha(raw),2)
        (root/'validation_supplement_integration_2026-12-07.json').write_text('{}');return pins
    def test_structure(self):
        i=Inspect();i.feed(p.render().decode());self.assertEqual(i.links,['integrated_demo/report.html','offline_explorer/report.html','validation_supplement_integration_2026-12-07.json']);self.assertEqual(i.ids,['validation']);self.assertEqual(i.regions,3)
    def test_values(self):
        s=p.render();self.assertIn(b'0.0078125',s);self.assertIn(b'-0.630755',s);self.assertIn(b'SCIENTIFIC HOLD',s);self.assertIn(b'calibration FAIL',s);self.assertIn(b'Mobile clipping',s)
    def test_repeat(self): self.assertEqual(p.render(),p.render())
    def test_run_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r)
            with patch.object(p,'PINS',pins):
                self.assertEqual(p.verify_sources(r),{'integrated_demo':2,'offline_explorer':2});h=p.run(r,'portal.html');self.assertEqual(h,p.sha((r/'portal.html').read_bytes()));self.assertRaises(FileExistsError,p.run,r,'portal.html')
    def test_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r);(r/'integrated_demo/report.html').write_text('changed')
            with patch.object(p,'PINS',pins): self.assertRaises(ValueError,p.run,r,'portal.html');self.assertFalse((r/'portal.html').exists())
    def test_pin(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r);(r/'offline_explorer/manifest.json').write_text('{}')
            with patch.object(p,'PINS',pins): self.assertRaises(ValueError,p.verify_sources,r)
    def test_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);self.assertRaises(ValueError,p.read,r,'../escape');self.assertRaises(ValueError,p.run,r,'../escape.html')
    def test_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r);a=r/'integrated_demo/report.html';a.unlink();a.symlink_to(r/'offline_explorer/report.html')
            with patch.object(p,'PINS',pins): self.assertRaises(ValueError,p.verify_sources,r)
    def test_gate(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r);a=r/'integrated_demo/manifest.json';m=json.loads(a.read_bytes());m['gates']['external_ingestion']='ALLOW';a.write_text(json.dumps(m));pins['integrated_demo']=(p.sha(a.read_bytes()),2)
            with patch.object(p,'PINS',pins): self.assertRaises(ValueError,p.verify_sources,r)
    def test_missing_evidence(self):
        with tempfile.TemporaryDirectory() as d:
            r=Path(d);pins=self.fixture(r);(r/'validation_supplement_integration_2026-12-07.json').unlink()
            with patch.object(p,'PINS',pins): self.assertRaises(ValueError,p.run,r,'portal.html')
if __name__=='__main__':unittest.main()
