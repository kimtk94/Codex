import unittest
from unittest.mock import patch
import canonical_mail_reader as adapter
from mail_keyed_read import read_keyed_rows
class CanonicalMailReaderTests(unittest.TestCase):
    def test_maps_staging_and_ignores_legacy(self):
        l=[""]*27;l[0]="legacy:All Emails:2";l[1]="All Emails";l[7]="<legacy@id>"
        s=[""]*27;s[0]="imap:INBOX|123|456";s[1]="CSS Git Ingest";s[4]="INBOX";s[5]="456";s[6]="123";s[7]="<new@id>";s[8]="2026-10-28T10:00:00+00:00";s[10]="contact@example.org";s[11]="taehoon.kim@novogene.com";s[14]="Test";s[20]="INBOUND"
        with patch.object(adapter.src,"api",side_effect=[{"values":[[adapter.HEAD[0]],[l[0]],[s[0]]]},{"values":[adapter.HEAD,l,s]},{"values":[[adapter.HEAD[0]],[l[0]],[s[0]]]}]):
            rows=adapter.read_staging_compatible(object())
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[1][0],"INBOX|123|456")
        self.assertEqual(rows[1][1],"<new@id>")
        self.assertEqual(rows[1][15],"INBOUND")
    def test_invalid_header_fails(self):
        with patch.object(adapter.src,"api",return_value={"values":[["wrong"]]}):
            with self.assertRaisesRegex(RuntimeError,"CANONICAL_SCHEMA_MISMATCH"):
                adapter.read_staging_compatible(object())

class KeyedMailReadTests(unittest.TestCase):
    def test_beyond_old_ceilings_and_physical_row_offsets(self):
        keys = [["key"]] + [[str(i)] for i in range(2, 60003)]
        keys[49999] = []
        keys[59999] = []
        calls = []
        def fetch(tab, area):
            calls.append(area)
            if area == "A:A":
                return keys
            start, end = (int(x) for x in __import__("re").findall(r"\d+", area))
            rows = [row + ["payload"] if row else [] for row in keys[start-1:end]]
            while rows and not rows[-1]:
                rows.pop()
            return rows
        rows = read_keyed_rows(fetch, "test", "N", page_rows=5000)
        self.assertEqual(len(rows), 60002)
        self.assertEqual(rows[49999], [])
        self.assertEqual(rows[59999], [])
        self.assertEqual(rows[60001], ["60002","payload"])
        self.assertIn("A60001:N60002", calls)
        self.assertEqual(calls.count("A:A"), 2)

    def test_page_omission_fails_closed(self):
        def fetch(tab, area):
            return [["key"], ["1"], ["2"]] if area == "A:A" else [["key"], ["1"]]
        with self.assertRaisesRegex(RuntimeError, "MAIL_PAGE_KEY_DRIFT"):
            read_keyed_rows(fetch, "test", "N")

    def test_source_growth_during_read_fails_closed(self):
        from unittest.mock import Mock
        fetch = Mock(side_effect=[[["key"],["1"]], [["key"],["1","data"]], [["key"],["1"],["2"]]])
        with self.assertRaisesRegex(RuntimeError, "MAIL_KEY_SNAPSHOT_DRIFT"):
            read_keyed_rows(fetch, "test", "N")

    def test_key_only_read_rechecks_and_does_not_fetch_payload(self):
        from unittest.mock import Mock
        rows = [["key"], ["1"], [], ["3"]]
        fetch = Mock(return_value=rows)
        self.assertEqual(read_keyed_rows(fetch,"test","A"),rows)
        self.assertEqual([call.args for call in fetch.call_args_list],[("test","A:A"),("test","A:A")])

    def test_empty_sheet_fails_closed(self):
        with self.assertRaisesRegex(RuntimeError, "MAIL_KEY_COLUMN_MISSING"):
            read_keyed_rows(lambda tab, area: [], "test", "N")

if __name__=="__main__":unittest.main()
