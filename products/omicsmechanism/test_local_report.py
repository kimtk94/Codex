import tempfile
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from html.parser import HTMLParser
import local_report as r

class Inspect(HTMLParser):
    def __init__(self):super().__init__();self.tags=[];self.ids=[];self.links=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);self.tags.append(tag)
        if "id" in a:self.ids.append(a["id"])
        if "href" in a:self.links.append(a["href"])
        if "src" in a or any(k.startswith("on") for k in a):raise AssertionError("active content")

class ReportTests(unittest.TestCase):
    def test_reproducible(self):
        self.assertEqual(r.render(),r.render())
    def test_structure(self):
        text=r.render().decode();p=Inspect();p.feed(text)
        self.assertEqual(p.tags.count("section"),3)
        self.assertEqual(p.tags.count("svg"),3)
        self.assertEqual(len(set(p.ids)),len(p.ids))
        self.assertEqual(p.links,["#base","#reversed","#ties"])
        self.assertFalse(set(p.tags)&{"script","iframe","form","input","object","embed"})
        self.assertIn("SYNTHETIC DEMO ONLY",text)
        self.assertIn("NOT_TESTED: tied ranks",text)
        self.assertIn("DISCORDANT",text)
        self.assertIn("NOT_EVALUABLE",text)
        self.assertEqual(p.tags.count("details"),27)
    def test_escape(self):
        self.assertEqual(r.e("<script>"),"&lt;script&gt;")
    def test_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/"bundles";shutil.copytree(r.ROOT,root)
            f=root/"base"/"results.json";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaises(ValueError):r.render(root)
    def test_cli_no_overwrite_or_input(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/"report.html";cmd=[sys.executable,str(Path(r.__file__).resolve()),"--output",str(out)]
            self.assertEqual(subprocess.run(cmd+["--input","external"],capture_output=True).returncode,2)
            self.assertFalse(out.exists())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,0)
            self.assertEqual(out.read_bytes(),r.render())
            self.assertEqual(subprocess.run(cmd,capture_output=True).returncode,2)
if __name__=="__main__":unittest.main()
