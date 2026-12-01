import unittest
from unittest.mock import Mock
from qq_year_uid_scope_audit import mailbox_year, resolve_roles, snapshot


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


if __name__ == "__main__":
    unittest.main()
