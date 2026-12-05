import hashlib
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from verified_artifact import verify_extract

class VerifiedArtifactTests(unittest.TestCase):
    def make_zip(self,root,entries):
        p=root/"a.zip"
        with zipfile.ZipFile(p,"w") as z:
            for name,body in entries:
                z.writestr(name,body)
        return p,"sha256:"+hashlib.sha256(p.read_bytes()).hexdigest()

    def test_verified_extract(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p,digest=self.make_zip(root,[("a/b.csv","test")])
            self.assertEqual(verify_extract(p,digest,root/"out"),1)
            self.assertEqual((root/"out/a/b.csv").read_text(),"test")

    def test_wrong_digest_rejected_before_publish(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p,digest=self.make_zip(root,[("data.csv","test")])
            with self.assertRaises(ValueError):
                verify_extract(p,"sha256:"+"0"*64,root/"out")
            self.assertFalse((root/"out").exists())

    def test_unsafe_path_and_symlink(self):
        for name in ("../escape","/absolute","a\\b"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as d:
                root=Path(d)
                p,digest=self.make_zip(root,[(name,"test")])
                with self.assertRaises(ValueError):
                    verify_extract(p,digest,root/"out")
                self.assertFalse((root/"out").exists())
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            i=zipfile.ZipInfo("link")
            i.create_system=3
            i.external_attr=(stat.S_IFLNK | 0o777)<<16
            p,digest=self.make_zip(root,[(i,"target")])
            with self.assertRaises(ValueError):
                verify_extract(p,digest,root/"out")

    def test_existing_destination_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            p,digest=self.make_zip(root,[("data","test")])
            (root/"out").mkdir()
            with self.assertRaises(ValueError):
                verify_extract(p,digest,root/"out")

if __name__=="__main__":
    unittest.main()
