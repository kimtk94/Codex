import unittest, tempfile, datetime as dt, lzma, struct, io, urllib.error
from pathlib import Path
import validation_adapter as a
DAY='2026-12-03'; NOW=dt.datetime(2026,12,3,17,tzinfo=a.UTC)
def fixture(duplicate=False,missing=False):
    times=list(range(0,3600000,10000));
    if duplicate: times.insert(1,0)
    if missing: times=[x for x in times if x//60000!=20]
    return lzma.compress(b''.join(struct.pack('>IIIff',x,110001,110000,1.,1.) for x in times))
RAW=fixture()
class T(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.calls=[]
    def tearDown(self): self.tmp.cleanup()
    def fetch(self,url): self.calls.append(url);return RAW
    def run_collect(self,fetch=None,day=DAY,split='validation',now=NOW,mode='SYNTHETIC'):return a.collect(day,split,self.root,now,fetch or self.fetch,mode)
    def test_pins(self): self.assertTrue(a.pins())
    def test_future(self):
        with self.assertRaisesRegex(ValueError,'SESSION_NOT_COMPLETE'):self.run_collect(now=NOW-dt.timedelta(hours=2))
        self.assertEqual(self.calls,[]);self.assertFalse(list(self.root.iterdir()))
    def test_oos(self):
        with self.assertRaisesRegex(ValueError,'OOS_LOCKED'):self.run_collect(day='2026-12-31',split='oos')
        self.assertEqual(self.calls,[])
    def test_wrong_date(self):
        with self.assertRaisesRegex(ValueError,'DATE_OUTSIDE_PLAN'):self.run_collect(day='2024-01-10')
        self.assertEqual(self.calls,[])
    def test_complete(self):
        r=self.run_collect();self.assertEqual(r['qc']['minutes'],660);self.assertEqual(r['synthetic_replay']['decisions'],396);self.assertEqual(len(self.calls),11);self.assertTrue(all('/EURUSD/2026/11/03/' in x for x in self.calls))
    def test_partial_retry(self):
        def fail(url):
            self.calls.append(url)
            if '08h_ticks' in url: raise urllib.error.HTTPError(url,503,'fixture',{},None)
            return RAW
        r=self.run_collect(fail);self.assertEqual(r['status'],'SESSION_HOLD');self.assertNotIn('synthetic_replay',r);self.assertEqual(sum(x['state']=='ACQUIRED' for x in r['hours']),10)
        self.calls.clear();r=self.run_collect();self.assertEqual(len(self.calls),1);self.assertIn('08h_ticks',self.calls[0]);self.assertEqual(sum(x['state']=='REUSED' for x in r['hours']),10);self.assertEqual(r['qc']['minutes'],660)
    def test_no_overwrite(self):
        self.run_collect();p=self.root/'SYNTHETIC'/DAY/'05.bi5';p.write_bytes(b'tamper');self.calls.clear();r=self.run_collect();self.assertEqual(r['status'],'SESSION_HOLD');self.assertEqual(self.calls,[]);self.assertEqual(p.read_bytes(),b'tamper')
    def test_duplicate(self): self.assertEqual(self.run_collect(lambda _:fixture(duplicate=True))['status'],'SESSION_HOLD')
    def test_missing_minute(self):self.assertEqual(self.run_collect(lambda _:fixture(missing=True))['status'],'SESSION_HOLD')
    def test_corrupt(self):self.assertEqual(self.run_collect(lambda _:b'invalid')['status'],'SESSION_HOLD')
    def test_partial_publication(self):
        p=self.root/'SYNTHETIC'/DAY;p.mkdir(parents=True);(p/'05.bi5').write_bytes(RAW);r=self.run_collect();self.assertEqual(r['hours'][0]['state'],'HOLD');self.assertEqual(len(self.calls),10)
    def test_provider_mode_no_scoring(self):
        r=self.run_collect(mode='PROVIDER_VALIDATION');self.assertNotIn('synthetic_replay',r);self.assertEqual(r['scoring'],'LOCKED')
    def test_mode_separate(self): self.run_collect();self.calls.clear();self.run_collect(mode='PROVIDER_VALIDATION');self.assertEqual(len(self.calls),11)
    def test_retry_upstream(self):
        calls=[]; sleeps=[]
        def opener(req,timeout):
            calls.append(req.full_url)
            if len(calls)<3: raise urllib.error.HTTPError(req.full_url,503,'fixture',{},None)
            return io.BytesIO(RAW)
        self.assertEqual(a.provider.fetch_raw('https://example.invalid',opener=opener,sleep=sleeps.append),RAW);self.assertEqual(sleeps,[5,10])
    def test_permanent_failure(self):
        calls=[]
        def opener(req,timeout):calls.append(1);raise urllib.error.HTTPError(req.full_url,403,'fixture',{},None)
        with self.assertRaises(urllib.error.HTTPError):a.provider.fetch_raw('https://example.invalid',opener=opener,sleep=lambda _:None)
        self.assertEqual(len(calls),1)
if __name__=='__main__':unittest.main(verbosity=2)
