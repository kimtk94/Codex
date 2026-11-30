"""Synthetic only: no mailbox or Sheets credentials."""
import unittest
from unittest.mock import Mock

from full_mailbox_coverage_audit import mailbox_coverage, select_readonly


class CoverageTests(unittest.TestCase):
    def probe(self, rows, counts=(b"2", b"2"), epochs=("7", "7"), status="OK",
              keys=None):
        im = Mock()
        im.select.side_effect = [("OK", [count]) for count in counts]
        im.uid.return_value = (status, rows)
        epoch = Mock(side_effect=epochs)
        result = mailbox_coverage(im, "INBOX", "INBOX",
                                  {"INBOX|7|1"} if keys is None else keys, epoch)
        self.assertTrue(all(c.kwargs == {"readonly": True}
                            for c in im.select.call_args_list))
        self.assertEqual(im.uid.call_count, 2)
        self.assertTrue(all(c.args == ("SEARCH", None, "ALL")
                            for c in im.uid.call_args_list))
        return result

    def test_exact_epoch_and_uid_membership(self):
        self.assertEqual(self.probe([b"1 2"]), {
            "folder": "INBOX", "imap_total": 2, "staging_covered": 1,
            "not_in_staging": 1, "uidvalidity_present": True})
        self.assertEqual(self.probe([b"1 2"], keys={"INBOX|8|1", "SENT|7|2"})
                         ["not_in_staging"], 2)

    def test_empty_mailbox_is_valid(self):
        self.assertEqual(self.probe([b""], counts=(b"0", b"0"))
                         ["imap_total"], 0)

    def test_malformed_or_incomplete_search_is_rejected(self):
        for rows in ([b"1", b"2"], [b"1 1"], [b"1 4294967296"],
                     [b"1 0"], [b"01 2"], [], [None]):
            with self.subTest(rows=rows), self.assertRaisesRegex(
                    ValueError, "SEARCH_UNAVAILABLE"):
                self.probe(rows)
        with self.assertRaisesRegex(ValueError, "SEARCH_UNAVAILABLE"):
            self.probe([b"1 2"], status="NO")
        with self.assertRaisesRegex(RuntimeError, "SEARCH_INCOMPLETE"):
            self.probe([b"1"])

    def test_epoch_or_count_changes_are_rejected(self):
        with self.assertRaisesRegex(RuntimeError, "EPOCH_CHANGED"):
            self.probe([b"1 2"], epochs=("7", "8"))
        with self.assertRaisesRegex(RuntimeError, "COUNT_CHANGED"):
            self.probe([b"1 2"], counts=(b"2", b"3"))

    def test_same_count_uid_replacement_is_rejected(self):
        im = Mock()
        im.select.return_value = ("OK", [b"2"])
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1 3"])]
        with self.assertRaisesRegex(RuntimeError, "MAILBOX_UID_SET_CHANGED"):
            mailbox_coverage(im, "INBOX", "INBOX", set(), Mock(return_value="7"))
        self.assertEqual(im.uid.call_count, 2)

    def test_second_search_malformed_is_rejected(self):
        im = Mock()
        im.select.return_value = ("OK", [b"2"])
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1 1"])]
        with self.assertRaisesRegex(ValueError, "SEARCH_UNAVAILABLE"):
            mailbox_coverage(im, "INBOX", "INBOX", set(), Mock(return_value="7"))

    def test_select_count_and_epoch_fail_closed(self):
        for rows in ([b""], [b"01"], [b"1", b"2"], [None], [b"4294967296"]):
            im = Mock()
            im.select.return_value = ("OK", rows)
            epoch = Mock()
            with self.assertRaisesRegex(RuntimeError, "COUNT_UNVERIFIED"):
                select_readonly(im, "INBOX", epoch)
            epoch.assert_not_called()
        im = Mock()
        im.select.return_value = ("OK", [b"1"])
        with self.assertRaisesRegex(RuntimeError, "UIDVALIDITY_UNAVAILABLE"):
            select_readonly(im, "INBOX", Mock(side_effect=RuntimeError(
                "UIDVALIDITY_UNAVAILABLE")))
        im.uid.assert_not_called()


if __name__ == "__main__":
    unittest.main()
