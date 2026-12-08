import hashlib
import tempfile
import unittest
import concurrent.futures
from pathlib import Path
import validation_adapter as a
import validation_checkpoint as c
import validation_receipt as r
from validation_head import Head
from validation_drive_store import DriveStore,FOLDER,ZIP
from test_validation_receipt import MemoryStore
from test_validation_adapter import RAW,DAY,NOW

class Request:
    def __init__(self,value): self.value=value
    def execute(self): return self.value

class FakeDrive:
    def __init__(self):
        self.meta={i:dict(id=i,name=i,mimeType=FOLDER,parents=p,trashed=False,capabilities={"canShare":True,"canAddChildren":True}) for i,p in [("leaf",["root"]),("root",[])]}
        self.perms={i:[dict(id="owner1",type="user",role="owner")] for i in self.meta}
        self.blobs={};self.creates=0
    def files(self): return self
    def permissions(self): return self
    def list(self,**kw): return Request({"permissions":self.perms[kw["fileId"]]})
    def get(self,**kw): return Request(self.meta[kw["fileId"]])
    def create(self,body,media_body,**kw):
        self.creates+=1;id="file"+str(self.creates)
        self.blobs[id]=media_body
        self.meta[id]=dict(id=id,**body,trashed=False,capabilities={"canShare":True},size=str(len(media_body)),md5Checksum=hashlib.md5(media_body).hexdigest())
        self.perms[id]=list(self.perms["leaf"])
        return Request({"id":id})
    def download(self,id,cap):
        if len(self.blobs[id])>cap: raise ValueError("cap")
        return self.blobs[id]

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.remote=FakeDrive()
        self.store=DriveStore(self.remote,["leaf","root"],{"owner1":"owner"},lambda b:b,self.remote.download)
        self.head=Head(self.root/"head.db")
    def tearDown(self): self.tmp.cleanup()
    def partial(self):
        def fetch(url):
            if "08h_ticks" in url: raise OSError("fixture")
            return RAW
        a.collect(DAY,"validation",self.root/"a",NOW,fetch,"SYNTHETIC")
        return c.pack(self.root/"a",DAY,"SYNTHETIC",NOW)[0]
    def publish(self,data,prior=None):
        return r.publish(self.store,data,DAY,"SYNTHETIC",NOW,prior)
    def advance(self,pair,expected=None):
        return self.head.advance(self.store,*pair,DAY,"SYNTHETIC",NOW,expected)
    def test_roundtrip(self):
        pair=self.publish(self.partial())
        self.assertEqual(self.advance(pair),"ADVANCED")
        self.assertEqual(Head(self.root/"head.db").current(DAY,"SYNTHETIC",NOW),pair)
        self.assertEqual(self.advance(pair,pair[1]),"UNCHANGED")
        r.restore(self.store,*pair,self.root/"b",DAY,"SYNTHETIC",NOW)
    def test_stale(self):
        pair=self.publish(self.partial());self.advance(pair)
        with self.assertRaisesRegex(ValueError,"STALE_HEAD"): self.advance(pair)
    def test_race(self):
        pair=self.publish(self.partial())
        def worker():
            try: return Head(self.root/"head.db").advance(self.store,*pair,DAY,"SYNTHETIC",NOW,None)
            except ValueError as exc: return str(exc)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:worker(),range(2)))
        self.assertCountEqual(results,["ADVANCED","STALE_HEAD"])
    def test_append(self):
        old=self.publish(self.partial());self.advance(old)
        r.restore(self.store,*old,self.root/"b",DAY,"SYNTHETIC",NOW)
        a.collect(DAY,"validation",self.root/"b",NOW,lambda _:RAW,"SYNTHETIC")
        new=self.publish(c.pack(self.root/"b",DAY,"SYNTHETIC",NOW)[0],old)
        self.assertEqual(self.advance(new,old[1]),"ADVANCED")
        self.assertEqual(self.head.current(DAY,"SYNTHETIC",NOW),new)
    def test_public_ancestor(self):
        self.remote.perms["root"].append(dict(id="public",type="anyone",role="reader"))
        with self.assertRaisesRegex(ValueError,"DRIVE_PERMISSION"): self.publish(self.partial())
        self.assertEqual(self.remote.creates,0)
    def test_wrong_parent(self):
        self.remote.meta["leaf"]["parents"]=["other"]
        with self.assertRaisesRegex(ValueError,"DRIVE_PARENT"): self.publish(self.partial())
        self.assertEqual(self.remote.creates,0)
    def test_unverified_permissions(self):
        self.remote.meta["leaf"]["capabilities"]["canShare"]=False
        with self.assertRaisesRegex(ValueError,"VISIBILITY"): self.publish(self.partial())
        self.assertEqual(self.remote.creates,0)
    def test_unapproved_writer(self):
        self.remote.perms["leaf"].append(dict(id="other",type="user",role="writer"))
        with self.assertRaisesRegex(ValueError,"DRIVE_PERMISSION"): self.publish(self.partial())
    def test_tamper(self):
        pair=self.publish(self.partial());self.remote.blobs["file1"]+=b"x"
        with self.assertRaises(ValueError): self.advance(pair)
        self.assertIsNone(self.head.current(DAY,"SYNTHETIC",NOW))
    def test_no_write_permission(self):
        self.remote.meta["leaf"]["capabilities"]["canAddChildren"]=False
        with self.assertRaisesRegex(ValueError,"DRIVE_WRITE_PERMISSION"): self.publish(self.partial())
    def test_file_scope(self):
        pair=self.publish(self.partial());self.remote.meta["file1"]["parents"]=["other"]
        with self.assertRaisesRegex(ValueError,"DRIVE_FILE_SCOPE"): self.advance(pair)

if __name__=="__main__": unittest.main()
