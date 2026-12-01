import unittest
from unittest.mock import Mock
from qq_legacy_identity_audit import targets, payload_for_uid, message_id, classify, verify_folder, repair_preview, integrated_preview, CANON_HEADER, CACHE_HEADER

class IdentityTests(unittest.TestCase):
    def test_target_filter(self):
        old=[["uid","message_id"],["1","<a@x>"],["2","<b@x>"],["SENT:3",""]]
        new=[["ingest_key","message_id","imap_uid","folder","uidvalidity"],
             ["INBOX|7|1","<a@x>","1","INBOX","7"],
             ["INBOX|7|2","<c@x>","2","INBOX","7"],
             ["Sent|8|3","<d@x>","3","Sent","8"]]
        self.assertEqual(set(targets([old,new],{"INBOX":"INBOX","SENT":"Sent"})),
                         {("INBOX","2"),("SENT","3")})
        with self.assertRaises(ValueError):
            targets([old,new+[new[-1]]],{"INBOX":"INBOX","SENT":"Sent"})

    def test_fetch_identity(self):
        payload=b"Message-ID: <a@x>\r\n\r\n"
        field=b"BODY[HEADER.FIELDS (MESSAGE-ID)] {"+str(len(payload)).encode()+b"}"
        first=b"1 (UID 3 "+field
        last=b"1 ("+field
        self.assertEqual(payload_for_uid([(first,payload),b")"],"3"),payload)
        self.assertEqual(payload_for_uid([(last,payload),b" UID 3)"],"3"),payload)
        for items in ([(first,payload),b" UID 3)"],[(last,payload),b" UID 4)"],
                      [(first,payload[:-1]),b")"],[(first,payload),b")",b"extra"]):
            with self.assertRaises(ValueError):
                payload_for_uid(items,"3")

    def test_header_and_case(self):
        self.assertEqual(message_id(b"Message-ID: <A@x>\r\n\r\n"),"<A@x>")
        for payload in (b"",b"Message-ID: <a@x>\r\n",b"Message-ID: <a@x>\r\nMessage-ID: <b@x>\r\n\r\n",
                        b"Message-ID: invalid\r\n\r\n",b"Subject: hidden\r\n\r\n"):
            with self.assertRaises(ValueError):
                message_id(payload)

    def test_classifications(self):
        self.assertEqual(classify("<a@x>",{"<a@x>"},{"<b@x>"}),"LEGACY_MATCH_ONLY")
        self.assertEqual(classify("<b@x>",{"<a@x>"},{"<b@x>"}),"STAGING_MATCH_ONLY")
        self.assertEqual(classify("<a@x>",{""},{"<a@x>"}),"ONE_BLANK_OTHER_MATCHES")
        self.assertEqual(classify("<c@x>",{"<a@x>"},{"<b@x>"}),"NEITHER_MATCH")
        self.assertEqual(classify("<a@x>",{"","<a@x>"},{"<a@x>"}),"AMBIGUOUS_STORED_ID")

    def test_epoch_hold_and_drift(self):
        im=Mock()
        im.select.return_value=("OK",[b"1"])
        candidates={"3":({"<a@x>"},{("8","<b@x>")})}
        resolver=Mock(side_effect=["7","7"])
        self.assertEqual(verify_folder(im,"INBOX",candidates,resolver),{"STAGING_EPOCH_HOLD":1})
        im.uid.assert_not_called()
        with self.assertRaises(ValueError):
            verify_folder(im,"INBOX",candidates,Mock(side_effect=["7","9"]))
        self.assertTrue(all(c.kwargs=={"readonly":True} for c in im.select.call_args_list))

    def test_bound_literal_absent_empty_and_malformed_are_distinct(self):
        im=Mock()
        im.select.return_value=("OK",[b"1"])
        candidates={"3":({""},{("7","")})}
        for payload,reason in ((b"\r\n","MESSAGE_ID_ABSENT"),
                               (b"Message-ID:\r\n\r\n","MESSAGE_ID_EMPTY"),
                               (b"Message-ID: invalid\r\n\r\n","MESSAGE_ID_MALFORMED"),
                               (b"Message-ID: <a@x>\r\nMessage-ID: <b@x>\r\n\r\n","MESSAGE_ID_MULTIPLE")):
            frame=b"1 (UID 3 BODY[HEADER.FIELDS (MESSAGE-ID)] {"+str(len(payload)).encode()+b"}"
            im.uid.return_value=("OK",[(frame,payload),b")"])
            self.assertEqual(verify_folder(im,"INBOX",candidates,Mock(return_value="7")),
                             {"ORIGINAL_HEADER_HOLD_"+reason:1})
        im.uid.return_value=("NO",[])
        self.assertEqual(verify_folder(im,"INBOX",candidates,Mock(return_value="7")),
                         {"ORIGINAL_HEADER_HOLD_FETCH_FAILED":1})
        im.uid.side_effect=ValueError("private diagnostic must not leak")
        self.assertEqual(verify_folder(im,"INBOX",candidates,Mock(return_value="7")),
                         {"ORIGINAL_HEADER_HOLD_PARSE_UNVERIFIED":1})

    def test_repair_preview_projection_and_collision(self):
        old=[["uid","message_id"],["3","<a@x>"]]
        new=[["ingest_key","message_id","imap_uid","folder","uidvalidity"],
             ["INBOX|7|3","<b@x>","3","INBOX","7"]]
        folders={"INBOX":"INBOX","SENT":"Sent"}
        proofs=[("INBOX|7|3","<b@x>","<a@x>")]
        report=repair_preview([old,new],folders,proofs)
        self.assertEqual(report["eligible_cells"],1)
        self.assertEqual(report["projected_changed_columns"],["B"])
        self.assertEqual(report["projected_other_cells_changed"],0)
        self.assertEqual(new[1][1],"<b@x>")
        self.assertNotIn("<a@x>",str(report))
        self.assertNotIn("INBOX|7|3",str(report))
        collision=new+[["INBOX|7|4","<A@x>","4","INBOX","7"]]
        self.assertEqual(repair_preview([old,collision],folders,proofs)["held"],
                         {"MESSAGE_ID_COLLISION":1})
        self.assertEqual(repair_preview([old+[old[1]],new],folders,proofs)["held"],
                         {"NONUNIQUE_SOURCE_ROW":1})
        self.assertEqual(repair_preview([old,new],folders,
                         [("INBOX|7|3","<c@x>","<a@x>")])["held"],
                         {"RAW_VALUE_MISMATCH":1})

    def test_legacy_proof_collected_only_after_uid_binding(self):
        im=Mock()
        im.select.return_value=("OK",[b"1"])
        payload=b"Message-ID: <a@x>\r\n\r\n"
        frame=b"1 (UID 3 BODY[HEADER.FIELDS (MESSAGE-ID)] {"+str(len(payload)).encode()+b"}"
        im.uid.return_value=("OK",[(frame,payload),b")"])
        proofs=[]
        counts=verify_folder(im,"INBOX",{"3":({"<a@x>"},{("7","<b@x>")})},
                             Mock(return_value="7"),proofs)
        self.assertEqual(counts,{"LEGACY_MATCH_ONLY":1})
        self.assertEqual(proofs,[("INBOX|7|3","<b@x>","<a@x>")])

    def test_integrated_preview_all_or_none(self):
        old=[["uid","message_id"],["3","<a@x>"]]
        stage=[["ingest_key","message_id","imap_uid","folder","uidvalidity"],
               ["INBOX|7|3","<b@x>","3","INBOX","7"]]
        canon=[CANON_HEADER,["legacy:All Emails:2","All Emails",2,"3","","","","<a@x>"],
               ["imap:INBOX|7|3","CSS Git Ingest",2,"","INBOX","3","7","<b@x>"]]
        folders={"INBOX":"INBOX","SENT":"Sent"}
        proofs=[("INBOX|7|3","<b@x>","<a@x>")]
        report=integrated_preview([old,stage,canon],[CACHE_HEADER],folders,proofs)
        self.assertEqual(report["projected_staging_b_cells"],1)
        self.assertEqual(report["projected_canonical_h_cells"],1)
        self.assertEqual(report["projected_other_cells_changed"],0)
        self.assertEqual(canon[2][7],"<b@x>")
        self.assertNotIn("<a@x>",str(report))
        report=integrated_preview([old,stage,canon],[CACHE_HEADER,["inbox:3","<b@x>","INBOX|7|3"]],folders,proofs)
        self.assertEqual(report["held"],{"CACHE_COLLISION_OR_PRESENT":1})
        self.assertEqual(report["projected_staging_b_cells"],0)
        self.assertEqual(report["projected_canonical_h_cells"],0)

    def test_integrated_lineage_and_stale_identity(self):
        old=[["uid","message_id"],["3","<a@x>"]]
        stage=[["ingest_key","message_id","imap_uid","folder","uidvalidity"],
               ["INBOX|7|3","<b@x>","3","INBOX","7"]]
        canon=[CANON_HEADER,["legacy:All Emails:2","All Emails",2,"3","","","","<a@x>"],
               ["imap:INBOX|7|3","CSS Git Ingest",2,"","INBOX","3","7","<c@x>"]]
        folders={"INBOX":"INBOX","SENT":"Sent"}
        proofs=[("INBOX|7|3","<b@x>","<a@x>")]
        report=integrated_preview([old,stage,canon],[CACHE_HEADER],folders,proofs)
        self.assertEqual(report["held"],{"CANONICAL_IDENTITY_MISMATCH":1})
        self.assertEqual(report["projected_staging_b_cells"],0)
        for invalid in (canon[:-1],canon+[canon[-1]]):
            with self.assertRaises(ValueError):
                integrated_preview([old,stage,invalid],[CACHE_HEADER],folders,proofs)

    def test_original_fetch(self):
        im=Mock()
        im.select.return_value=("OK",[b"1"])
        payload=b"Message-ID: <b@x>\r\n\r\n"
        frame=b"1 (UID 3 BODY[HEADER.FIELDS (MESSAGE-ID)] {"+str(len(payload)).encode()+b"}"
        im.uid.return_value=("OK",[(frame,payload),b")"])
        counts=verify_folder(im,"INBOX",{"3":({"<a@x>"},{("7","<b@x>")})},Mock(return_value="7"))
        self.assertEqual(counts,{"STAGING_MATCH_ONLY":1})
        im.uid.assert_called_once_with("FETCH","3","(UID BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")

if __name__=="__main__":
    unittest.main()
