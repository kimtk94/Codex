import unittest
from unittest.mock import Mock
from qq_year_uid_scope_audit import (mailbox_year, resolve_roles, snapshot,
                                    cross_sink, feishu_key_snapshot, safe_failure, checked, AuditFailure,
                                    bound_gap_metadata, date_header_bucket, gap_metadata)
import hashlib


def make_imap():
    im = Mock()
    im.select.return_value = ("OK", [b"4"])
    im.uid.side_effect = lambda _, __, *args: ("OK", [{
        ("ALL",): b"1 2 3 4",
        ("BEFORE", "01-Jan-2026"): b"1",
        ("SINCE", "01-Jan-2026", "BEFORE", "01-Jan-2027"): b"2 3",
        ("SINCE", "01-Jan-2027"): b"4",
        ("SINCE", "31-Dec-2025", "BEFORE", "02-Jan-2027"): b"1 2 3",
    }[args]])
    return im


class YearScopeTests(unittest.TestCase):
    def test_year_and_padding(self):
        im = make_imap()
        result = mailbox_year(im, "INBOX", "INBOX", {"INBOX|7|2"}, Mock(return_value="7"))
        self.assertEqual(result["server_calendar_2026_uids"], 2)
        self.assertEqual(result["server_calendar_2026_staging_covered"], 1)
        self.assertEqual(result["server_calendar_2026_not_in_staging"], 1)
        self.assertEqual(result["boundary_extra_uids"], 1)
        self.assertTrue(all(c.kwargs == {"readonly": True} for c in im.select.call_args_list))
        self.assertTrue(all(c.args[0] == "SEARCH" for c in im.uid.call_args_list))

    def test_partition_overlap(self):
        im = make_imap()
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1"]),
                              ("OK", [b"1 2"]), ("OK", [b""]), ("OK", [b"1 2"])]
        with self.assertRaisesRegex(ValueError, "OVERLAP"):
            snapshot(im)

    def test_partition_incomplete(self):
        im = make_imap()
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1"]),
                              ("OK", [b""]), ("OK", [b""]), ("OK", [b"1 2"])]
        with self.assertRaisesRegex(ValueError, "INCOMPLETE"):
            snapshot(im)

    def test_bad_padding(self):
        im = make_imap()
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1"]),
                              ("OK", [b"2"]), ("OK", [b""]), ("OK", [b"1"])]
        with self.assertRaisesRegex(ValueError, "PADDED"):
            snapshot(im)

    def test_epoch_drift(self):
        with self.assertRaisesRegex(ValueError, "EPOCH_CHANGED"):
            mailbox_year(make_imap(), "INBOX", "INBOX", set(),
                         Mock(side_effect=["7", "7", "8"]))

    def test_count_drift(self):
        im = make_imap()
        im.select.side_effect = [("OK", [b"4"]), ("OK", [b"4"]), ("OK", [b"5"])]
        with self.assertRaisesRegex(ValueError, "COUNT_CHANGED"):
            mailbox_year(im, "INBOX", "INBOX", set(), Mock(return_value="7"))

    def test_same_count_date_partition_drift(self):
        im = make_imap()
        im.uid.side_effect = [
            ("OK", [b"1 2"]), ("OK", [b"1"]), ("OK", [b"2"]),
            ("OK", [b""]), ("OK", [b"1 2"]),
            ("OK", [b"1 2"]), ("OK", [b""]), ("OK", [b"1 2"]),
            ("OK", [b""]), ("OK", [b"1 2"])]
        im.select.return_value = ("OK", [b"2"])
        with self.assertRaisesRegex(ValueError, "SCOPE_CHANGED"):
            mailbox_year(im, "INBOX", "INBOX", set(), Mock(return_value="7"))

    def test_noselect_and_ambiguity(self):
        self.assertEqual(resolve_roles([("INBOX", "()"), ("Sent", r"(\sent)"),
                                        ("Other", r"(\noselect \sent)")]),
                         (("INBOX", "INBOX"), ("SENT", "Sent")))
        with self.assertRaisesRegex(ValueError, "AMBIGUOUS"):
            resolve_roles([("INBOX", "()"), ("Sent", r"(\sent)"),
                           ("Sent items", r"(\sent)")])



class CrossSinkTests(unittest.TestCase):
    def digest(self, uid):
        return hashlib.sha256(("INBOX|7|" + str(uid)).encode()).hexdigest()

    def test_four_disjoint_memberships(self):
        result = cross_sink({b"1",b"2",b"3",b"4"}, {b"1",b"2",b"3",b"4",b"5"},
                            "INBOX","7","INBOX", {"INBOX|7|1","INBOX|7|2"},
                            {self.digest(1):"INBOUND",self.digest(3):"INBOUND"})
        self.assertEqual(result["server_calendar_cross_sink"],
                         {"both":1,"css_only":1,"feishu_only":1,"neither":1})
        self.assertEqual(result["padded_candidate_not_in_feishu"], 3)

    def test_direction_mismatch_holds(self):
        with self.assertRaisesRegex(ValueError,"DIRECTION_MISMATCH"):
            cross_sink({b"1"},{b"1"},"INBOX","7","INBOX",set(),
                       {self.digest(1):"OUTBOUND"})

    def fake(self, pages):
        q = Mock()
        q.SMOKE_KEY = "smoke"
        q.plain_field.side_effect = lambda v: v or ""
        q.get_fields.return_value = [{"field_name": x,"type":1}
                                     for x in ("Mail Key","Direction")]
        q.api.side_effect = pages
        return q

    def item(self, n):
        return {"record_id":str(n),"fields":{"Mail Key":self.digest(n),"Direction":"INBOUND"}}

    def test_readonly_pagination(self):
        q = self.fake([{"total":2,"items":[self.item(1)],"has_more":True,"page_token":"p"},
                       {"total":2,"items":[self.item(2)],"has_more":False}])
        self.assertEqual(len(feishu_key_snapshot(q,"t","/path")),2)
        self.assertTrue(all(c.args[0]=="GET" for c in q.api.call_args_list))

    def test_truncated_page_holds(self):
        q = self.fake([{"total":2,"items":[self.item(1)],"has_more":False}])
        with self.assertRaisesRegex(ValueError,"PAGE_COUNT"):
            feishu_key_snapshot(q,"t","/path")

    def test_projection_ignored_holds(self):
        item = self.item(1)
        item["fields"]["Body Excerpt"]="synthetic"
        q = self.fake([{"total":1,"items":[item],"has_more":False}])
        with self.assertRaisesRegex(ValueError,"PROJECTION_UNSUPPORTED"):
            feishu_key_snapshot(q,"t","/path")

    def test_duplicate_key_holds(self):
        item = self.item(1)
        other = dict(item, record_id="2")
        q = self.fake([{"total":2,"items":[item,other],"has_more":False}])
        with self.assertRaisesRegex(ValueError,"KEY_OR_DIRECTION"):
            feishu_key_snapshot(q,"t","/path")

class DiagnosticTests(unittest.TestCase):
    def test_known_phase_and_reason(self):
        r = safe_failure("FEISHU_FIRST", ValueError("FEISHU_PAGE_COUNT"))
        self.assertEqual(r["phase"], "FEISHU_FIRST")
        self.assertEqual(r["reason"], "FEISHU_PAGE_COUNT")

    def test_arbitrary_data_never_echoed(self):
        r = safe_failure("synthetic-private-phase", ValueError("synthetic-private-payload"))
        self.assertEqual(r["phase"], "UNKNOWN")
        self.assertEqual(r["reason"], "UNCLASSIFIED")
        self.assertNotIn("synthetic-private", str(r))

    def test_safe_api_code_only(self):
        class SafeError(RuntimeError):
            pass
        self.assertEqual(safe_failure("FEISHU_FIRST", SafeError("year_scope_read_keys_HTTP_429"))["reason"],
                         "FEISHU_API_HTTP_429")
        self.assertEqual(safe_failure("FEISHU_FIRST", SafeError("year_scope_read_keys_HTTP_429 private"))["reason"],
                         "FEISHU_SAFE_ERROR_OTHER")

    def test_wrapper_propagates_safe_failure(self):
        with self.assertRaises(AuditFailure) as e:
            checked("IMAP_INBOX", Mock(side_effect=ValueError("MAILBOX_COUNT_CHANGED")))
        self.assertEqual(e.exception.report["reason"], "MAILBOX_COUNT_CHANGED")
        self.assertEqual(e.exception.report["phase"], "IMAP_INBOX")

class GapMetadataTests(unittest.TestCase):
    def reply(self, payload, uid=b"7", date=b"01-Jan-2026 00:00:00 +0900", length=None):
        meta = (b'1 (UID ' + uid + b' INTERNALDATE "' + date +
                b'" BODY[HEADER.FIELDS (DATE)] {' + str(len(payload) if length is None else length).encode() + b'}')
        return "OK", [(meta,payload),b")"]

    def test_bound_date_header_and_internaldate(self):
        im = Mock()
        im.uid.return_value = self.reply(b"Date: Thu, 1 Jan 2026 00:00:00 +0900\r\n\r\n")
        self.assertEqual(bound_gap_metadata(im,b"7"),("2026","2026"))
        self.assertIn("BODY.PEEK[HEADER.FIELDS (DATE)]",im.uid.call_args.args[2])

    def test_missing_duplicate_and_naive_header(self):
        for payload, expected in ((b"\r\n","DATE_ABSENT"),
            (b"Date: Thu, 1 Jan 2026 00:00:00 -0000\r\n\r\n","TIMEZONE_UNVERIFIED"),
            (b"Date: Thu, 1 Jan 2026 00:00:00 +0900\r\nDate: Thu, 1 Jan 2026 00:00:00 +0900\r\n\r\n","DATE_DUPLICATE")):
            self.assertEqual(date_header_bucket(payload),expected)

    def test_kst_cutoff_and_upper_bound(self):
        self.assertEqual(date_header_bucket(b"Date: Wed, 31 Dec 2025 14:59:59 +0000\r\n\r\n"),"PRE_2026")
        self.assertEqual(date_header_bucket(b"Date: Thu, 31 Dec 2026 15:00:00 +0000\r\n\r\n"),"POST_2026")

    def test_wrong_uid_or_literal_never_certified(self):
        im=Mock()
        for reply in (self.reply(b"\r\n",uid=b"8"),self.reply(b"\r\n",length=3)):
            im.uid.return_value=reply
            self.assertEqual(bound_gap_metadata(im,b"7"),("UID_OR_LITERAL_UNVERIFIED",)*2)

    def test_gap_cap_before_fetch(self):
        im=Mock()
        uids={str(i).encode() for i in range(1,202)}
        with self.assertRaisesRegex(ValueError,"CAP_EXCEEDED"):
            gap_metadata(im,uids,uids,"INBOX","7",set(),{})
        im.uid.assert_not_called()

    def test_gap_set_targets_only_feishu_missing(self):
        im=Mock()
        im.uid.return_value=self.reply(b"\r\n",uid=b"7")
        present=hashlib.sha256(b"INBOX|9|8").hexdigest()
        result=gap_metadata(im,{b"7",b"8"},{b"7",b"8"},"INBOX","9",
                            {"INBOX|9|7"},{present:"INBOUND"})
        self.assertEqual(result["target_count"],1)
        self.assertEqual(result["classifications"][0]["sink"],"CSS_ONLY")
        self.assertEqual(im.uid.call_count,1)

if __name__ == "__main__":
    unittest.main()
