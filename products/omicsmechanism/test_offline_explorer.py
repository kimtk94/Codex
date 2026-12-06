import tempfile, shutil, unittest
from pathlib import Path
from html.parser import HTMLParser
import offline_explorer as x
import bundle_verify as bv

class Inspect(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.links=[];self.details=0;self.summaries=0;self.svgs=0;self.regions=0
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        assert tag not in {"script","iframe","form","object","embed","input"}
        assert "src" not in a and not any(k.startswith("on") for k in a)
        if "id" in a:self.ids.append(a["id"])
        if "href" in a:self.links.append(a["href"])
        self.details+=tag=="details";self.summaries+=tag=="summary";self.svgs+=tag=="svg"
        if a.get("role")=="region":
            assert a.get("tabindex")=="0" and a.get("aria-label")
            self.regions+=1

class ExplorerTests(unittest.TestCase):
    def test_structure(self):
        content,_,counts=x.render()
        p=Inspect();p.feed(content.decode())
        self.assertEqual(p.details,p.summaries)
        self.assertEqual(p.details,12)
        self.assertEqual(p.svgs,12)
        self.assertGreaterEqual(p.regions,24)
        self.assertEqual(len(p.ids),len(set(p.ids)))
        self.assertTrue(all(h[1:] in p.ids for h in p.links if h.startswith("#")))
        self.assertTrue(all(h.startswith("#") or h=="pinned_mrna_report.html" for h in p.links))
        self.assertEqual(sum(c["edges"] for c in counts.values()),36)
        self.assertIn(b"LEGACY COMPETITIVE CALIBRATION FAIL",content)
    def test_repeat_hashes(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/"a",Path(d)/"b"
            m=x.run(a);self.assertEqual(m,x.run(b))
            for k,v in m["output_sha256"].items():
                self.assertEqual(bv.digest((a/k).read_bytes()),v)
            with self.assertRaises(FileExistsError):x.run(a)
    def test_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            shutil.copytree(x.ROOT/"integrated_demo",root/"integrated_demo")
            f=root/"integrated_demo/report.html";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaises(ValueError):x.render(root)
    def test_graph_digest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name in ("integrated_demo","demo_bundles"):
                shutil.copytree(x.ROOT/name,root/name)
            f=root/"bundle_network_validation_2026-12-07.json"
            r=bv.parse(bv.read(x.ROOT/f.name));r["scenarios"][0]["graph_sha256"]="0"*64
            import json
            f.write_text(json.dumps(r),encoding="utf-8")
            with self.assertRaises(ValueError):x.render(root)
