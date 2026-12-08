#!/usr/bin/env python3
"""Offline safety checks for the isolated QQ Mail -> Feishu connector."""
import email.message
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import qq_mail_ingest as q


class MailFeishuTests(unittest.TestCase):
    def test_record_list_internal_error_retries_same_get_only(self):
        def response(code, data=None):
            return io.BytesIO(q.json.dumps({"code": code, "data": data}).encode())
        payload = {"items": [], "has_more": False}
        with mock.patch.object(q.urllib.request, "urlopen", side_effect=[
                response(1255001), response(1255001), response(0, payload)]) as opened, \
             mock.patch.object(q.time, "sleep") as sleep:
            self.assertEqual(q.api("GET", "/records?page_token=synthetic",
                                   action="record_list"), payload)
            self.assertEqual(opened.call_count, 3)
            self.assertTrue(all(c.args[0] is opened.call_args_list[0].args[0]
                                for c in opened.call_args_list))
            self.assertEqual(sleep.call_args_list, [mock.call(2), mock.call(4)])

    def test_record_list_internal_error_exhaustion_fails_closed(self):
        def failure(*args, **kwargs):
            return io.BytesIO(b'{"code":1255001}')
        with mock.patch.object(q.urllib.request, "urlopen", side_effect=failure) as opened, \
             mock.patch.object(q.time, "sleep") as sleep:
            with self.assertRaisesRegex(q.SafeError, "^record_list_CODE_1255001$"):
                q.api("GET", "/records", action="record_list")
            self.assertEqual(opened.call_count, 3)
            self.assertEqual(sleep.call_args_list, [mock.call(2), mock.call(4)])

    def test_internal_error_does_not_retry_other_actions_or_writes(self):
        for method, action in (("POST", "record_list"), ("GET", "table_list"),
                               ("POST", "record_create")):
            with self.subTest(method=method, action=action), \
                 mock.patch.object(q.urllib.request, "urlopen",
                                   return_value=io.BytesIO(b'{"code":1255001}')) as opened, \
                 mock.patch.object(q.time, "sleep") as sleep:
                with self.assertRaisesRegex(q.SafeError, "^" + action + "_CODE_1255001$"):
                    q.api(method, "/synthetic", action=action)
                self.assertEqual(opened.call_count, 1)
                sleep.assert_not_called()

    def test_key_is_stable_and_folder_uidvalidity_scoped(self):
        self.assertEqual(q.key("INBOX", "7", "42"), q.key("INBOX", "7", "42"))
        self.assertNotEqual(q.key("INBOX", "7", "42"), q.key("Sent", "7", "42"))
        self.assertNotEqual(q.key("INBOX", "7", "42"), q.key("INBOX", "8", "42"))

    def test_select_uids_backfills_and_prioritizes_latest(self):
        self.assertEqual(q.select_uids([b"1", b"2", b"3", b"4", b"5", b"6"], 4),
                         [b"1", b"2", b"5", b"6"])

    def test_decode_mail_strips_attachment_and_extracts_ids(self):
        m = email.message.EmailMessage()
        m["Message-ID"] = "<abc@example.com>"
        m["Subject"] = "Invoice AMEA2026042239 H209SC26065705"
        m["From"] = "Client <Client@example.com>"
        m["To"] = "sales@example.com"
        m.set_content("Safe mail text")
        m.add_attachment(b"SECRET_ATTACHMENT", maintype="application", subtype="octet-stream",
                         filename="secret.bin")
        row = q.decode_mail(m.as_bytes(), "INBOX", "INBOUND", "10", "15")
        self.assertEqual(row["Body Excerpt"], "Safe mail text")
        self.assertNotIn("SECRET_ATTACHMENT", row["Body Excerpt"])
        self.assertEqual(row["AMEA"], "AMEA2026042239")
        self.assertEqual(row["H Project"], "H209SC26065705")
        self.assertEqual(row["From"], "client@example.com")

    def test_existing_rejects_duplicate_keys(self):
        dup = [{"record_id": "rec1", "fields": {"Mail Key": [{"text": "X"}]}},
               {"record_id": "rec2", "fields": {"Mail Key": [{"text": "X"}]}}]
        with mock.patch.object(q, "list_all", return_value=dup):
            with self.assertRaisesRegex(q.SafeError, "DUPLICATE_MAIL_KEYS"):
                q.existing("token", "path")

    def test_rejects_wrong_target_schema_without_writes(self):
        fields = [{"field_name": n, "type": 1} for n in q.FIELDS if n != "Mail Key"]
        with mock.patch.object(q, "find_table", return_value="tblABC"), \
             mock.patch.object(q, "get_fields", return_value=fields), \
             mock.patch.object(q, "api") as requests:
            with self.assertRaisesRegex(q.SafeError, "STAGING_SCHEMA_MISMATCH"):
                q.ensure_table("token", "/root")
            requests.assert_not_called()

    def test_smoke_checks_readback(self):
        with mock.patch.object(q, "write_record", return_value="rec123") as write, \
             mock.patch.object(q, "api", return_value={
                 "record": {"fields": {"Mail Key": [{"text": q.SMOKE_KEY}]}}}) as fetch:
            indexed = {}
            q.smoke("token", "/table", indexed)
            self.assertEqual(indexed[q.SMOKE_KEY], "rec123")
            self.assertEqual(write.call_count, 1)
            self.assertEqual(fetch.call_count, 1)

    def test_probe_never_calls_writes_or_reads_customer_mail(self):
        with mock.patch.object(q, "required", side_effect=["mail", "pass"]), \
             mock.patch.object(q, "auth", return_value=("token", "/base")), \
             mock.patch.object(q, "find_table", return_value=None), \
             mock.patch.object(q.imaplib, "IMAP4_SSL") as server, \
             mock.patch.object(q, "ensure_table") as ensure, \
             mock.patch.object(q, "smoke") as smoke:
            server.return_value.__enter__.return_value.login.return_value = ("OK", [])
            server.return_value.__enter__.return_value.list.return_value = (
                "OK", [b'() "/" "Sent Messages"'])
            q.run("probe")
            ensure.assert_not_called()
            smoke.assert_not_called()

    def test_sync_does_not_write_synthetic_smoke_row(self):
        with mock.patch.object(q, "required", side_effect=["mail", "pass"]), \
             mock.patch.object(q, "auth", return_value=("token", "/base")), \
             mock.patch.object(q, "find_table", return_value="tbl123"), \
             mock.patch.object(q, "ensure_table", return_value="/table"), \
             mock.patch.object(q, "existing", return_value={}), \
             mock.patch.object(q, "collect_from_imap", return_value=[]), \
             mock.patch.object(q, "smoke") as smoke, \
             mock.patch.object(q, "write_record") as write, \
             mock.patch.object(q.imaplib, "IMAP4_SSL") as server:
            server.return_value.__enter__.return_value.login.return_value = ("OK", [])
            server.return_value.__enter__.return_value.list.return_value = (
                "OK", [b'() "/" "Sent Messages"'])
            q.run("sync")
            smoke.assert_not_called()
            write.assert_not_called()

    def test_normal_sync_closes_imap_before_index_and_record_writes(self):
        from contextlib import contextmanager
        active=[]
        events=[]
        session=mock.Mock()
        session.login.return_value=("OK",[])
        @contextmanager
        def connect(*args,**kwargs):
            self.assertFalse(active)
            active.append(True)
            events.append("open")
            try:
                yield session
            finally:
                active.clear()
                events.append("closed")
        def ensure(*args):
            self.assertFalse(active)
            events.append("ensure")
            return "/table"
        def existing(*args):
            self.assertFalse(active)
            events.append("index")
            return {"known":"recKnown"}
        def collect(*args):
            self.assertTrue(active)
            events.append("collect")
            self.assertEqual(args[1],{"known":"recKnown"})
            return [{"Mail Key":"known"},{"Mail Key":"new"}]
        def write(*args):
            self.assertFalse(active)
            events.append("write")
            self.assertEqual(args[2],{"Mail Key":"new"})
            return "recNew"
        with mock.patch.object(q.imaplib,"IMAP4_SSL",side_effect=connect), \
             mock.patch.object(q,"folders",return_value=(("INBOX","INBOUND"),)), \
             mock.patch.object(q,"ensure_table",side_effect=ensure), \
             mock.patch.object(q,"existing",side_effect=existing), \
             mock.patch.object(q,"collect_from_imap",side_effect=collect), \
             mock.patch.object(q,"write_record",side_effect=write) as w:
            q.sync_normal("synthetic","synthetic","token","/base")
        self.assertEqual(events,["open","closed","ensure","index","open","collect","closed","write"])
        w.assert_called_once()

    def test_normal_sync_collect_abort_never_writes_partial_mail(self):
        with mock.patch.object(q.imaplib,"IMAP4_SSL") as server, \
             mock.patch.object(q,"folders",return_value=()), \
             mock.patch.object(q,"ensure_table",return_value="/table"), \
             mock.patch.object(q,"existing",return_value={}), \
             mock.patch.object(q,"collect_from_imap",side_effect=q.imaplib.IMAP4.abort("private server error")), \
             mock.patch.object(q,"write_record") as w:
            server.return_value.__enter__.return_value.login.return_value=("OK",[])
            with self.assertRaisesRegex(q.SafeError,"^QQ_NORMAL_IMAP_ABORT_READ_ONLY_COLLECT$"):
                q.sync_normal("synthetic","synthetic","token","/base")
            self.assertEqual(server.call_count,2)
            w.assert_not_called()

    def test_normal_sync_ambiguous_write_not_retried(self):
        with mock.patch.object(q.imaplib,"IMAP4_SSL") as server, \
             mock.patch.object(q,"folders",return_value=()), \
             mock.patch.object(q,"ensure_table",return_value="/table"), \
             mock.patch.object(q,"existing",return_value={}), \
             mock.patch.object(q,"collect_from_imap",return_value=[{"Mail Key":"one"},{"Mail Key":"two"}]), \
             mock.patch.object(q,"write_record",side_effect=q.SafeError("WRITE_UNVERIFIED")) as w:
            server.return_value.__enter__.return_value.login.return_value=("OK",[])
            with self.assertRaisesRegex(q.SafeError,"^WRITE_UNVERIFIED$"):
                q.sync_normal("synthetic","synthetic","token","/base")
            self.assertEqual(server.call_count,2)
            w.assert_called_once()

    def test_html_sanitizes_script(self):
        m = email.message.EmailMessage()
        m.set_content('<p>Hello</p><script>secret</script>', subtype="html")
        self.assertEqual(q.extract_body(m), "Hello")


    def test_timeout_phase_is_safe_and_never_retries_writes(self):
        for failing_phase, expected, expected_writes in (
            ("existing", "FEISHU_INDEX", 0),
            ("collect_from_imap", "IMAP_COLLECT", 0),
            ("write_record", "FEISHU_WRITE", 1),
        ):
            with self.subTest(phase=failing_phase), \
                 mock.patch.object(q, "required", side_effect=["mail", "pass"]), \
                 mock.patch.object(q, "auth", return_value=("token", "/base")), \
                 mock.patch.object(q, "find_table", return_value="tbl123"), \
                 mock.patch.object(q, "ensure_table", return_value="/table"), \
                 mock.patch.object(q, "existing", return_value={}) as index, \
                 mock.patch.object(q, "collect_from_imap", return_value=[{"Mail Key": "synthetic"}]) as collect, \
                 mock.patch.object(q, "write_record") as write, \
                 mock.patch.object(q.imaplib, "IMAP4_SSL") as server:
                im = server.return_value.__enter__.return_value
                im.login.return_value = ("OK", [])
                im.list.return_value = ("OK", [b'() "/" "Sent Messages"'])
                {"existing": index, "collect_from_imap": collect, "write_record": write}[failing_phase].side_effect = TimeoutError("PRIVATE_DETAIL")
                with self.assertRaises(q.SafeError) as error:
                    q.run("sync")
                self.assertEqual(str(error.exception), "QQ_MAIL_TIMEOUT_" + expected)
                self.assertEqual(write.call_count, expected_writes)


    def test_key_audit_searches_two_folders_readonly(self):
        im = mock.Mock()
        im.select.return_value = ("OK", [])
        im.response.side_effect = [("UIDVALIDITY", [b"7"]), ("UIDVALIDITY", [b"8"])]
        im.uid.side_effect = [("OK", [b"1 2"]), ("OK", [b"1"])]
        with mock.patch.object(q, "folders", return_value=(("INBOX", "INBOUND"), ("Sent", "OUTBOUND"))):
            source = q.candidate_key_snapshot(im)
        self.assertEqual(source, ({q.key("INBOX", "7", "1"), q.key("INBOX", "7", "2"), q.key("Sent", "8", "1")},
                                 frozenset({("INBOX", "7"), ("Sent", "8")})))
        self.assertEqual(im.select.call_args_list, [mock.call('"INBOX"', readonly=True), mock.call('"Sent"', readonly=True)])
        self.assertTrue(all(call.args == ("SEARCH", None, "SINCE", "31-Dec-2025") for call in im.uid.call_args_list))


    def test_empty_folder_epoch_change_is_visible(self):
        im = mock.Mock()
        im.select.return_value = ("OK", [])
        im.response.side_effect = [("UIDVALIDITY", [b"7"]), ("UIDVALIDITY", [b"8"]),
                                   ("UIDVALIDITY", [b"7"]), ("UIDVALIDITY", [b"9"])]
        im.uid.side_effect = [("OK", [b"1"]), ("OK", [b""]),
                              ("OK", [b"1"]), ("OK", [b""])]
        with mock.patch.object(q, "folders", return_value=(("INBOX", "INBOUND"), ("Sent", "OUTBOUND"))):
            first = q.candidate_key_snapshot(im)
            second = q.candidate_key_snapshot(im)
        self.assertEqual(first[0], second[0])
        self.assertNotEqual(first, second)


    def test_key_audit_rejects_invalid_epoch_or_duplicate_uid(self):
        for epoch, uids in [(b"0", b"1"), (b"4294967296", b"1"), (b"7", b"1 1")]:
            im = mock.Mock()
            im.select.return_value = ("OK", [])
            im.response.return_value = ("UIDVALIDITY", [epoch])
            im.uid.return_value = ("OK", [uids])
            with mock.patch.object(q, "folders", return_value=(("INBOX", "INBOUND"), ("Sent", "OUTBOUND"))):
                with self.assertRaises(q.SafeError):
                    q.candidate_key_snapshot(im)


    def test_strict_pagination_rejects_incomplete_or_cyclic_pages(self):
        def page(items, more, token=None, total=None):
            result = {"items": items, "has_more": more}
            if token is not None:
                result["page_token"] = token
            if total is not None:
                result["total"] = total
            return result
        cases = (
            ([{}], "INVALID_PAGE"),
            ([page([], "false")], "INVALID_PAGE"),
            ([page([], True, "a")], "EMPTY_CONTINUATION_PAGE"),
            ([page([1], True, 123)], "INVALID_PAGE_TOKEN"),
            ([page([1], False, total=True)], "INVALID_PAGE_TOTAL"),
            ([page([1], True, "a", 2), page([2], False, total=3)], "PAGE_TOTAL_CHANGED"),
            ([page([1], False, total=2)], "PAGE_TOTAL_MISMATCH"),
            ([page([1], True, "a"), page([2], True, "b"), page([3], True, "a")], "PAGE_TOKEN_CYCLE"),
        )
        for pages, reason in cases:
            with self.subTest(reason=reason), mock.patch.object(q, "api", side_effect=pages) as api:
                with self.assertRaises(q.SafeError) as error:
                    q.list_all("/records", "token", "read", strict=True)
                self.assertEqual(str(error.exception), "QQ_KEY_AUDIT_" + reason)
                self.assertEqual(api.call_count, len(pages))
                self.assertTrue(all(call.args[0] == "GET" for call in api.call_args_list))


    def test_strict_pagination_reads_complete_pages_and_preserves_legacy(self):
        pages = [{"items": [1], "has_more": True, "page_token": "a", "total": 2},
                 {"items": [2], "has_more": False, "total": 2}]
        with mock.patch.object(q, "api", side_effect=pages) as api:
            self.assertEqual(q.list_all("/records", "token", "read", strict=True), [1, 2])
            self.assertEqual(api.call_count, 2)
            self.assertIn("page_token=a", api.call_args_list[1].args[1])
        with mock.patch.object(q, "api", return_value={}):
            self.assertEqual(q.list_all("/records", "token", "read"), [])


    def test_strict_candidate_sink_rejects_all_invalid_rows(self):
        x, y = [q.key("INBOX", "7", str(i)) for i in (1, 2)]
        def row(rid, key):
            return {"record_id": rid, "fields": {"Mail Key": key}}
        cases = (
            ([None], "INVALID_SINK_ROW"),
            ([{"record_id": "rec1"}], "INVALID_SINK_ROW"),
            ([row(None, x)], "INVALID_SINK_RECORD_ID"),
            ([row(" ", x)], "INVALID_SINK_RECORD_ID"),
            ([row("rec1", x), row("rec1", y)], "DUPLICATE_SINK_RECORD_ID"),
            ([row("rec1", None)], "BLANK_SINK_KEY"),
            ([row("rec1", " ")], "BLANK_SINK_KEY"),
            ([row("rec1", "PRIVATE_BAD_KEY")], "INVALID_SINK_KEY"),
            ([row("rec1", x), row("rec2", x)], "DUPLICATE_SINK_KEY"),
            ([row("rec1", q.SMOKE_KEY), row("rec2", q.SMOKE_KEY)], "DUPLICATE_SINK_KEY"),
        )
        for records, reason in cases:
            with self.subTest(reason=reason), mock.patch.object(q, "list_all", return_value=records):
                with self.assertRaises(q.SafeError) as error:
                    q.strict_candidate_sink_index("token", "/table")
                self.assertEqual(str(error.exception), "QQ_KEY_AUDIT_" + reason)


    def test_strict_candidate_sink_retains_all_valid_rows_and_writer_unchanged(self):
        x = q.key("INBOX", "7", "1")
        records = [{"record_id": "rec1", "fields": {"Mail Key": [{"text": x}]}},
                   {"record_id": "rec2", "fields": {"Mail Key": q.SMOKE_KEY}}]
        with mock.patch.object(q, "list_all", return_value=records) as read:
            self.assertEqual(q.strict_candidate_sink_index("token", "/table"), {x: "rec1", q.SMOKE_KEY: "rec2"})
            read.assert_called_once_with("/table/records", "token", "record_list", strict=True)
        with mock.patch.object(q, "list_all", return_value=records + [{"record_id": "rec3", "fields": {}}]):
            self.assertEqual(q.existing("token", "/table"), {x: "rec1", q.SMOKE_KEY: "rec2"})
            with self.assertRaisesRegex(q.SafeError, "BLANK_SINK_KEY"):
                q.strict_candidate_sink_index("token", "/table")


    def test_candidate_comparison_is_aggregate_and_excludes_smoke(self):
        x, y, z = [q.key("INBOX", "7", str(i)) for i in range(1, 4)]
        self.assertEqual(q.compare_candidate_keys({x, y}, {x, z, q.SMOKE_KEY}),
                         {"source_candidates": 2, "sink_keys": 2, "matched": 1,
                          "candidate_only": 1, "sink_only": 1})


    def test_key_audit_mode_never_calls_writer_and_refuses_source_drift(self):
        x, y = q.key("INBOX", "7", "1"), q.key("INBOX", "7", "2")
        epochs = frozenset({("INBOX", "7"), ("Sent", "8")})
        changed_epochs = frozenset({("INBOX", "7"), ("Sent", "9")})
        for variant in ("stable", "keys_changed", "empty_epoch_changed", "sink_changed"):
            stable = variant == "stable"
            source_changed = variant in ("keys_changed", "empty_epoch_changed")
            second = ({y}, epochs) if variant == "keys_changed" else ({x}, changed_epochs if variant == "empty_epoch_changed" else epochs)
            sink_second = {x: "replacement"} if variant == "sink_changed" else {x: "rec"}
            with mock.patch.object(q, "required", return_value="synthetic"), \
                 mock.patch.object(q, "auth", return_value=("token", "/base")), \
                 mock.patch.object(q, "find_table", return_value="tbl"), \
                 mock.patch.object(q, "folders", return_value=(("INBOX", "INBOUND"), ("Sent", "OUTBOUND"))), \
                 mock.patch.object(q, "candidate_key_snapshot", side_effect=[({x}, epochs), second]), \
                 mock.patch.object(q, "strict_candidate_sink_index", side_effect=[{x: "rec"}, sink_second]) as strict, \
                 mock.patch.object(q, "existing") as legacy, \
                 mock.patch.object(q, "ensure_table") as ensure, \
                 mock.patch.object(q, "write_record") as write, \
                 mock.patch.object(q, "api") as api, \
                 mock.patch.object(q.imaplib, "IMAP4_SSL") as server:
                server.return_value.__enter__.return_value.login.return_value = ("OK", [])
                if stable:
                    q.run("key-audit")
                else:
                    reason = "SOURCE_CHANGED" if source_changed else "SINK_CHANGED"
                    with self.assertRaisesRegex(q.SafeError, "QQ_KEY_AUDIT_" + reason):
                        q.run("key-audit")
                self.assertEqual(strict.call_args_list, [mock.call("token", "/base/tables/tbl")] * (1 if source_changed else 2))
                legacy.assert_not_called()
                ensure.assert_not_called()
                write.assert_not_called()
                api.assert_not_called()




    def test_strict_index_never_returns_partial_on_later_page_internal_error(self):
        first = {"code": 0, "data": {"items": [{"record_id": "synthetic"}],
                                     "has_more": True, "page_token": "next", "total": 2}}
        def response(payload):
            return io.BytesIO(q.json.dumps(payload).encode())
        with mock.patch.object(q.urllib.request, "urlopen", side_effect=[
                response(first), response({"code": 1255001}),
                response({"code": 1255001}), response({"code": 1255001})]) as opened, \
             mock.patch.object(q.time, "sleep") as sleep:
            with self.assertRaisesRegex(q.SafeError, "^record_list_CODE_1255001$"):
                q.list_all("/records", "synthetic", "record_list", strict=True)
            self.assertEqual(opened.call_count, 4)
            self.assertEqual(sleep.call_args_list, [mock.call(2), mock.call(4)])
            requests = [call.args[0] for call in opened.call_args_list]
            self.assertEqual([r.get_method() for r in requests], ["GET"] * 4)
            self.assertTrue(all(r is requests[1] for r in requests[1:]))
            self.assertNotEqual(requests[0].full_url, requests[1].full_url)

if __name__ == "__main__":
    unittest.main()
