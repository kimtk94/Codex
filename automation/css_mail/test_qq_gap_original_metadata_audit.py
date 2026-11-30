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
