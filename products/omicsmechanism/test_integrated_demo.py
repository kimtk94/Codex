import tempfile
import unittest
import subprocess
import sys
from pathlib import Path
from html.parser import HTMLParser
import integrated_demo as d
import bundle_verify as bv

class Inspect(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.href=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        assert tag not in {"script","iframe","form","object","embed","input"}
        assert "src" not in a and not any(k.startswith("on") for k in a)
        if "id" in a:self.ids.append(a["id"])
        if "href" in a:self.href.append(a["href"])

class IntegratedTests(unittest.TestCase):
    def test_repeat_and_verify(self):
        with tempfile.TemporaryDirectory() as p:
            a,b=Path(p)/"a",Path(p)/"b"
            x,y=d.run(a),d.run(b)
            self.assertEqual(x,y)
            self.assertEqual((a/"manifest.json").read_bytes(),(b/"manifest.json").read_bytes())
            self.assertEqual(x,d.verify(a,d.sha((a/"manifest.json").read_bytes())))
    def test_gates_and_row_counts(self):
        with tempfile.TemporaryDirectory() as p:
            a=Path(p)/"a";d.run(a)
            z=bv.parse((a/"results.json").read_bytes())
            self.assertEqual(z["scientific_validation"],"HOLD")
            self.assertEqual(z["v2"]["legacy_calibration"],"FAIL")
            self.assertEqual(z["v1"]["fixture_relationship"],"INDEPENDENT_DEG_FIXTURE")
            self.assertFalse(z["v2"]["sample_level"]["scientific_significance_authorized"])
            self.assertFalse(z["v3"]["beta"]["scientific_significance_authorized"])
            self.assertFalse(z["v3"]["reference_da"]["absolute_abundance_inference_authorized"])
            self.assertFalse(z["v4"]["association_inference_authorized"])
            self.assertEqual(len(z["v4"]["pairs"]),8)
            self.assertEqual(len(z["v4"]["rows"]),9)
            self.assertEqual(len(z["v3"]["reference_da"]["rows"]),2)
    def test_html(self):
        with tempfile.TemporaryDirectory() as p:
            a=Path(p)/"a";d.run(a);s=(a/"report.html").read_text(encoding="utf-8")
            t=Inspect();t.feed(s)
            self.assertEqual(t.ids,["v1","v2","v3","v4","evidence"])
            self.assertEqual(t.href,["#v1","#v2","#v3","#v4","#evidence","pinned_mrna_report.html"])
            self.assertIn("SCIENTIFIC VALIDATION HOLD",s)
            self.assertIn("calibration FAILED",s)
            self.assertIn("SCIENTIFIC CALIBRATION FAIL",(a/"pinned_mrna_report.html").read_text(encoding="utf-8"))
    def test_tamper(self):
        with tempfile.TemporaryDirectory() as p:
            a=Path(p)/"a";d.run(a);digest=d.sha((a/"manifest.json").read_bytes())
            with self.assertRaises(ValueError):d.verify(a,"0"*64)
            f=a/"mrna"/"genes.tsv";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaises(ValueError):d.verify(a,digest)
    def test_extra(self):
        with tempfile.TemporaryDirectory() as p:
            a=Path(p)/"a";d.run(a);digest=d.sha((a/"manifest.json").read_bytes())
            (a/"extra").mkdir()
            with self.assertRaises(ValueError):d.verify(a,digest)
    def test_cli(self):
        with tempfile.TemporaryDirectory() as p:
            a=Path(p)/"a";cmd=[sys.executable,str(Path(d.__file__).resolve()),"--output",str(a)]
            self.assertEqual(subprocess.run(cmd+["--input","external"],capture_output=True).returncode,2)
            self.assertFalse(a.exists())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            digest=d.sha((a/"manifest.json").read_bytes())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
            self.assertEqual(digest,d.sha((a/"manifest.json").read_bytes()))
