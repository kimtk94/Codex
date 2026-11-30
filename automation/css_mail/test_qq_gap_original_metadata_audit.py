import unittest
from qq_gap_original_metadata_audit import select_targets,bound_header
from test_annual_gap_membership_audit import fixture

class OriginalGapTests(unittest.TestCase):
    def test_only_backfill_absent_from_all_sinks(self):
        args=fixture()
        self.assertEqual(len(select_targets(*args[:5])),1)
        args[4].append(["209126001037","2026-10","","2,200 KRW"])
        self.assertEqual(select_targets(*args[:5]),{})
    def test_header_requires_exact_uid_and_length(self):
        literal=b"From: css@novogene-amea.com\r\nSubject: Notice: Invoice Issued & Statement Confirmed\r\n\r\n"
        frame=b"1 (UID 41037 BODY[HEADER.FIELDS (FROM SUBJECT IN-REPLY-TO)] {"+str(len(literal)).encode()+b"}"
        rows=[(frame,literal),b")"]
        self.assertIsNotNone(bound_header("OK",rows,"41037"))
        self.assertIsNone(bound_header("OK",rows,"41038"))
        self.assertIsNone(bound_header("OK",[(frame,literal+b"x"),b")"],"41037"))

    def test_stale_inventory_diagnostic_but_invalid_scan_blocks(self):
        import datetime as dt
        from qq_gap_original_metadata_audit import diagnostic_freshness
        now=dt.datetime(2026,11,30,tzinfo=dt.timezone.utc)
        row={"year":"2026","last_run_utc":"2026-11-22T08:35:12+00:00","status":"SCAN_COMPLETE"}
        self.assertEqual(diagnostic_freshness([row],now)["status"],"STALE_INVENTORY_DIAGNOSTIC_ONLY")
        self.assertEqual(diagnostic_freshness([{**row,"last_run_utc":"2026-11-29T12:00:00+00:00"}],now)["status"],"SOURCE_FRESH")
        for change in ({"status":"FAILED"},{"last_run_utc":"2026-12-01T00:00:00+00:00"},{"last_run_utc":"bad"}):
            with self.assertRaises(ValueError):diagnostic_freshness([{**row,**change}],now)
