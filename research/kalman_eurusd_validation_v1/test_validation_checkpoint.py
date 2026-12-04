import datetime as dt
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
import validation_adapter as a
import validation_checkpoint as c
from test_validation_adapter import RAW, DAY, NOW

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.calls=[]
    def tearDown(self): self.tmp.cleanup()
    def fetch(self,url):
        self.calls.append(url)
        if "08h_ticks" in url: raise OSError("fixture failure")
        return RAW
    def partial(self):
        a.collect(DAY,"validation",self.root/"a",NOW,self.fetch,"SYNTHETIC")
        return c.pack(self.root/"a",DAY,"SYNTHETIC",NOW)
    def test_due(self):
        self.assertEqual(c.due_dates(NOW),[DAY])
        self.assertEqual(c.due_dates(NOW-dt.timedelta(hours=2)),[])
        self.assertEqual(len(c.due_dates(dt.datetime(2027,5,1,tzinfo=a.UTC))),20)
    def test_cross_runner_resume(self):
        data,pin=self.partial()
        self.assertGreater(c.restore(data,pin,self.root/"b",DAY,"SYNTHETIC",NOW),20)
        calls=[]
        def good(url): calls.append(url); return RAW
        r=a.collect(DAY,"validation",self.root/"b",NOW,good,"SYNTHETIC")
        self.assertEqual(r["status"],"SESSION_QC_PASS_UNCERTIFIED")
        self.assertEqual(len(calls),1);self.assertIn("08h_ticks",calls[0])
        self.assertEqual(sum(x["state"]=="REUSED" for x in r["hours"]),10)
    def test_deterministic(self):
        data,pin=self.partial()
        self.assertEqual((data,pin),c.pack(self.root/"a",DAY,"SYNTHETIC",NOW))
    def test_pin(self):
        data,pin=self.partial()
        with self.assertRaisesRegex(ValueError,"ARCHIVE_PIN"):
            c.restore(data+b"x",pin,self.root/"b",DAY,"SYNTHETIC",NOW)
        self.assertFalse((self.root/"b").exists())
    def test_existing(self):
        data,pin=self.partial()
        c.restore(data,pin,self.root/"b",DAY,"SYNTHETIC",NOW)
        with self.assertRaises(FileExistsError):
            c.restore(data,pin,self.root/"b",DAY,"SYNTHETIC",NOW)
    def test_mode(self):
        data,pin=self.partial()
        with self.assertRaisesRegex(ValueError,"MANIFEST_MISMATCH"):
            c.restore(data,pin,self.root/"b",DAY,"PROVIDER_VALIDATION",NOW)
    def test_oos(self):
        data,pin=self.partial()
        with self.assertRaisesRegex(ValueError,"DATE_OUTSIDE_PLAN"):
            c.restore(data,pin,self.root/"b","2026-12-31","SYNTHETIC",NOW)
    def test_path(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,"w") as z:
            z.writestr("checkpoint.json","{}");z.writestr("../escape","bad")
        data=b.getvalue()
        with self.assertRaisesRegex(ValueError,"ZIP_PATH"):
            c.restore(data,c.sha(data),self.root/"b",DAY,"SYNTHETIC",NOW)
        self.assertFalse((self.root/"b").exists())
    def test_corrupt_pair(self):
        self.partial()
        (self.root/"a"/"SYNTHETIC"/DAY/"05.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"PAIR_MISMATCH"):
            c.pack(self.root/"a",DAY,"SYNTHETIC",NOW)

if __name__=="__main__": unittest.main()
