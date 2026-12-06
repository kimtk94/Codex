#!/usr/bin/env python3
"""Offline-only QQ intake plan tests. No QQ IMAP or Google Sheets access."""
import io
import os
import unittest
from contextlib import redirect_stdout
from unittest import mock

import incremental_sync as sync


class DummyIMAP:
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        return False
    def login(self, user, password):
        pass
    def logout(self):
        pass


class QQIntakePlanTests(unittest.TestCase):
    def test_mode_defaults_to_existing_apply_but_allows_plan(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(sync.ingest_mode(), "apply")
        with mock.patch.dict(os.environ, {"CSS_MAIL_MODE": "plan"}):
            self.assertEqual(sync.ingest_mode(), "plan")

    def test_unrecognized_mode_blocks_before_auth(self):
        with mock.patch.dict(os.environ, {"CSS_MAIL_MODE": "apply_unsafe"}), \
             mock.patch.object(sync, "authorize") as authorize:
            with self.assertRaisesRegex(RuntimeError, "CSS_MAIL_MODE_INVALID"):
                sync.main()
            authorize.assert_not_called()

    def test_plan_does_not_create_tab_append_or_send(self):
        calls = []
        def sheets_api(session, method, url, **kwargs):
            calls.append((method, url))
            if method != "GET":
                raise AssertionError("No write permitted in plan mode")
            if "/values/" in url:
                return {"values": [sync.COLS]}
            self.fail("unexpected Sheets API path")
        row = ["new-key", "mid", "456", "INBOX", "uv", "2026-11-17T14:00:00Z"] + [""] * 12
        self.assertEqual(len(row), len(sync.COLS))
        stream = io.StringIO()
        with mock.patch.dict(os.environ, {
                "CSS_MAIL_MODE": "plan",
                "CSS_QQ_MAIL_ADDRESS": "synthetic@example.invalid",
                "CSS_QQ_MAIL_AUTH_CODE": "synthetic"},
                clear=True), \
             mock.patch.object(sync, "authorize", return_value=object()), \
             mock.patch.object(sync, "api", side_effect=sheets_api), \
             mock.patch.object(sync, "ensure_tab") as ensure, \
             mock.patch.object(sync, "existing_keys", side_effect=[set(), set()]) as keys, \
             mock.patch.object(sync.imaplib, "IMAP4_SSL", return_value=DummyIMAP()), \
             mock.patch.object(sync, "folder_names",
                               return_value=[("Sent", "\\sent")]), \
             mock.patch.object(sync, "collect", side_effect=[[row], []]) as collect, \
             redirect_stdout(stream):
            sync.main()
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(x[0] == "GET" for x in calls))
        self.assertEqual(keys.call_count, 2)
        self.assertEqual(collect.call_count, 2)
        ensure.assert_not_called()
        output = stream.getvalue()
        self.assertIn("CSS_MAIL_PLAN_PASS pending_new=1", output)
        self.assertIn("CSS_MAIL_PLAN_STATUS=SINK_LAG", output)
        self.assertIn("no_business_writes=1", output)
        self.assertNotIn("synthetic@example.invalid", output)
        self.assertNotIn("CSS_MAIL_SYNC_PASS", output)

    def test_read_only_header_preflight_fails_closed(self):
        with mock.patch.object(sync, "api", return_value={"values": []}) as api:
            with self.assertRaisesRegex(RuntimeError, "CSS_MAIL_PLAN_STAGING_HEADER_INVALID"):
                sync.check_tab_readonly(object())
        api.assert_called_once()
        self.assertEqual(api.call_args.args[1], "GET")

    def test_existing_scheduled_apply_mode_still_appends_only_new(self):
        api_calls = []
        def fake_api(s, method, url, **kwargs):
            api_calls.append(method)
            if method == "POST":
                self.assertIn(":append", url)
                self.assertEqual(len(kwargs["json"]["values"]), 1)
            return {}
        row = ["key"] + [""] * (len(sync.COLS) - 1)
        with mock.patch.dict(os.environ, {
                "CSS_MAIL_MODE": "apply",
                "CSS_QQ_MAIL_ADDRESS": "synthetic@example.invalid",
                "CSS_QQ_MAIL_AUTH_CODE": "synthetic"}, clear=True), \
             mock.patch.object(sync, "authorize", return_value=object()), \
             mock.patch.object(sync, "ensure_tab") as ensure, \
             mock.patch.object(sync, "existing_keys", side_effect=[set(), set()]), \
             mock.patch.object(sync.imaplib, "IMAP4_SSL", return_value=DummyIMAP()), \
             mock.patch.object(sync, "folder_names",
                               return_value=[("Sent", "\\sent")]), \
             mock.patch.object(sync, "collect", side_effect=[[row], []]), \
             mock.patch.object(sync, "api", side_effect=fake_api), \
             redirect_stdout(io.StringIO()):
            sync.main()
        ensure.assert_called_once()
        self.assertEqual(api_calls, ["POST"])


class MessageIdDiagnosticTests(unittest.TestCase):
    def parse(self, value):
        from email.parser import BytesParser
        from email.policy import default
        msg=BytesParser(policy=default).parsebytes(value,headersonly=True)
        parsed=str(msg.get("Message-ID",""))
        return parsed,sync.message_id_diagnostic(msg,parsed)

    def test_valid_header_preserved(self):
        value="A"*26+"B"*40+"@example.invalid"
        parsed,state=self.parse(("Message-ID: <"+value+">\r\n\r\n").encode())
        self.assertEqual(parsed,"<"+value+">")
        self.assertEqual(state,"NO_OBSERVED_LOSS")

    def test_space_and_fold_reproduce_26_character_prefix(self):
        prefix="A"*26
        tail="B"*40+"@example.invalid"
        for separator in (" ","\r\n ","\r\n\t"):
            with self.subTest(separator=repr(separator)):
                parsed,state=self.parse(("Message-ID: <"+prefix+separator+tail+">\r\n\r\n").encode())
                self.assertEqual(parsed.strip("<>"),prefix)
                self.assertEqual(state,"PARSER_PREFIX_LOSS")

    def test_absent_empty_duplicate_are_distinct(self):
        for raw,expected in [
            (b"Subject: synthetic\r\n\r\n","MISSING_HEADER"),
            (b"Message-ID: \r\n\r\n","EMPTY_HEADER"),
            (b"Message-ID: <a@example.invalid>\r\nMessage-ID: <b@example.invalid>\r\n\r\n","DUPLICATE_HEADER"),
        ]:
            self.assertEqual(self.parse(raw)[1],expected)

    def test_review_disposition_never_repairs_or_certifies(self):
        from email.parser import BytesParser
        from email.policy import default
        cases=[
            (b"Message-ID: <Ab.c@example.invalid>\r\n\r\n","EXACT_SYNTAX_CANDIDATE_ONLY"),
            (b"Subject: test\r\n\r\n","PRESERVE_MISSING"),
            (b"Message-ID: \r\n\r\n","PRESERVE_MISSING"),
            (b"Message-ID: <AAAAAAAAAAAAAAAAAAAAAAAAAA tail@example.invalid>\r\n\r\n","MALFORMED_OR_TRUNCATED_REVIEW"),
            (b"Message-ID: <a@example.invalid>\r\nMessage-ID: <b@example.invalid>\r\n\r\n","MALFORMED_OR_TRUNCATED_REVIEW"),
            (b"Message-ID: <a@example.invalid> extra\r\n\r\n","SYNTAX_OR_RAW_DIFFERENCE_REVIEW"),
        ]
        for raw,wanted in cases:
            with self.subTest(wanted=wanted):
                msg=BytesParser(policy=default).parsebytes(raw,headersonly=True)
                parsed=str(msg.get("Message-ID",""))
                got=sync.message_id_review_disposition(msg,parsed)
                if wanted=="SYNTAX_OR_RAW_DIFFERENCE_REVIEW":
                    self.assertIn(got,(wanted,"MALFORMED_OR_TRUNCATED_REVIEW"))
                else:self.assertEqual(got,wanted)
                self.assertNotIn("example.invalid",got)

    def test_length_cap_is_not_prefix_loss(self):
        value="A"*310+"@example.invalid"
        parsed,state=self.parse(("Message-ID: <"+value+">\r\n\r\n").encode())
        self.assertGreater(len(parsed),300)
        self.assertEqual(state,"LENGTH_CAP_REVIEW")

    def test_unbracketed_defect_not_certified(self):
        parsed,state=self.parse(b"Message-ID: a@example.invalid\r\n\r\n")
        self.assertEqual(state,"PARSER_DEFECT_REVIEW")


class HistoricalHeaderTests(unittest.TestCase):
    def test_overlap_target_partition_and_duplicate_legacy(self):
        prefix="A"*26
        legacy=[["uid","Message-ID"],["10","<"+prefix+"tail@example.invalid>"],["11",""],["12",""],["12",""]]
        def row(uid,mid):
            return ["INBOX|7|"+uid,mid,uid,"INBOX","7"]+[""]*13
        targets=sync.historical_candidates([sync.COLS,row("10",prefix),row("11",""),row("12","")],legacy)
        self.assertEqual([x[3] for x in targets],["PREFIX_CONFLICT","BOTH_BLANK"])
        with self.assertRaisesRegex(RuntimeError,"STAGE_KEY_HOLD"):
            sync.historical_candidates([sync.COLS,row("10",prefix),row("10",prefix)],legacy)

    def test_original_literal_binding_and_prefix_reproduction(self):
        prefix="A"*26
        long=prefix+"tail@example.invalid"
        raw=("Message-ID: <"+prefix+" "+long[26:]+">\r\n\r\n").encode()
        def rows(uid,raw):
            return [(("1 (UID "+uid+" BODY[HEADER.FIELDS (MESSAGE-ID)] {"+str(len(raw))+"}").encode(),raw),b")"]
        self.assertEqual(sync.historical_header_result("OK",rows("10",raw),"10","PREFIX_CONFLICT",prefix,long),"ORIGINAL_REPRODUCES_STAGING_PREFIX")
        self.assertEqual(sync.historical_header_result("OK",rows("11",raw),"10","PREFIX_CONFLICT",prefix,long),"HEADER_BINDING_HOLD")
        self.assertEqual(sync.historical_header_result("OK",rows("10",b"\r\n"),"10","BOTH_BLANK","",""),"ORIGINAL_ABSENT_OR_EMPTY")
        self.assertEqual(sync.historical_header_result("OK",rows("10",raw),"10","BOTH_BLANK","",""),"ORIGINAL_NONBLANK_OR_DEFECT_REVIEW")


if __name__ == "__main__":
    unittest.main()
