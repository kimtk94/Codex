import json
import tempfile
import unittest
from pathlib import Path
import validation_adapter as a
import validation_checkpoint as c
import validation_receipt as r
from test_validation_adapter import RAW, DAY, NOW

class MemoryStore:
    def __init__(self): self.items={}; self.writes=0; self.corrupt=False
    def create(self,name,data):
        if name in self.items: raise ValueError("DUPLICATE")
        key=str(len(self.items)+1)
        self.items[key]=data+b"x" if self.corrupt else data
        self.writes+=1
        return key
    def get(self,key): return self.items[key]

class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.store=MemoryStore()
        self.calls=[]
    def tearDown(self): self.tmp.cleanup()
    def partial(self):
        def fetch(url):
            if "08h_ticks" in url: raise OSError("fixture")
            return RAW
        a.collect(DAY,"validation",self.root/"a",NOW,fetch,"SYNTHETIC")
        return c.pack(self.root/"a",DAY,"SYNTHETIC",NOW)[0]
    def pub(self,data,prior=None): return r.publish(self.store,data,DAY,"SYNTHETIC",NOW,prior)
    def test_roundtrip(self):
        raw,pin=self.pub(self.partial())
        self.assertGreater(r.restore(self.store,raw,pin,self.root/"b",DAY,"SYNTHETIC",NOW),20)
        self.assertEqual(self.store.writes,1)
    def test_append(self):
        old=self.pub(self.partial())
        r.restore(self.store,*old,self.root/"b",DAY,"SYNTHETIC",NOW)
        def fetch(url): self.calls.append(url); return RAW
        a.collect(DAY,"validation",self.root/"b",NOW,fetch,"SYNTHETIC")
        new=self.pub(c.pack(self.root/"b",DAY,"SYNTHETIC",NOW)[0],old)
        first,second=map(json.loads,(old[0],new[0]))
        self.assertEqual(second["version"],2)
        self.assertEqual(second["previous_receipt_sha256"],old[1])
        self.assertTrue(all(second["members"][n]==h for n,h in first["members"].items()))
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.store.writes,2)
    def test_idempotent(self):
        data=self.partial(); first=self.pub(data)
        self.assertEqual(first,self.pub(data,first));self.assertEqual(self.store.writes,1)
    def test_readback_failure(self):
        data=self.partial();self.store.corrupt=True
        with self.assertRaises(ValueError): self.pub(data)
    def test_receipt_pin(self):
        raw,pin=self.pub(self.partial())
        with self.assertRaisesRegex(ValueError,"RECEIPT_PIN"):
            r.restore(self.store,raw+b" ",pin,self.root/"b",DAY,"SYNTHETIC",NOW)
    def test_remote_tamper(self):
        raw,pin=self.pub(self.partial());self.store.items["1"]+=b"x"
        with self.assertRaises(ValueError): r.restore(self.store,raw,pin,self.root/"b",DAY,"SYNTHETIC",NOW)
        self.assertFalse((self.root/"b").exists())
    def test_mode(self):
        raw,pin=self.pub(self.partial())
        with self.assertRaisesRegex(ValueError,"RECEIPT_IDENTITY"):
            r.verify_receipt(raw,pin,DAY,"PROVIDER_VALIDATION",NOW)
    def test_rollback(self):
        data=self.partial();old=self.pub(data)
        folder=self.root/"a"/"SYNTHETIC"/DAY
        (folder/"05.bi5").unlink();(folder/"05.json").unlink()
        reduced=c.pack(self.root/"a",DAY,"SYNTHETIC",NOW)[0]
        with self.assertRaisesRegex(ValueError,"PRIOR_MEMBER_CHANGED"): self.pub(reduced,old)
        self.assertEqual(self.store.writes,1)
    def test_oos(self):
        raw,pin=self.pub(self.partial())
        with self.assertRaisesRegex(ValueError,"DATE_OUTSIDE_PLAN"):
            r.restore(self.store,raw,pin,self.root/"b","2026-12-31","SYNTHETIC",NOW)

if __name__=="__main__": unittest.main()
