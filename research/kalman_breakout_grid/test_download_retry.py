import io
import unittest
import urllib.error
from download_hour import fetch_raw

class RetryTests(unittest.TestCase):
    def test_503_then_success(self):
        calls=[]
        delays=[]
        def opener(req,timeout):
            calls.append(req.full_url)
            if len(calls)==1:
                raise urllib.error.HTTPError(req.full_url,503,"unavailable",{},None)
            return io.BytesIO(b"archive")
        self.assertEqual(fetch_raw("https://example.invalid",opener=opener,sleep=delays.append),b"archive")
        self.assertEqual(len(calls),2)
        self.assertEqual(delays,[5])

    def test_404_not_retried(self):
        calls=[]
        def opener(req,timeout):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url,404,"missing",{},None)
        with self.assertRaises(urllib.error.HTTPError):
            fetch_raw("https://example.invalid",opener=opener,sleep=lambda n:None)
        self.assertEqual(len(calls),1)

    def test_exhausted_retry_fails(self):
        delays=[]
        def opener(req,timeout):
            raise urllib.error.URLError("offline")
        with self.assertRaises(urllib.error.URLError):
            fetch_raw("https://example.invalid",opener=opener,sleep=delays.append)
        self.assertEqual(delays,[5,10,20])
