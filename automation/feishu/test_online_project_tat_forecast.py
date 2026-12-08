#!/usr/bin/env python3
"""Synthetic-only project TAT publishing safety regression."""
import copy
import unittest
from unittest.mock import patch
import online_project_tat_forecast as m

def meta():
    return {"sheets":[{"properties":{"title":title,"sheetId":i+1,
                 "gridProperties":{"rowCount":2000,"columnCount":24}}}
                 for i,(title,_,_) in enumerate(m.TARGETS)]}

def row(head,value):
    return [value]+[""]*(len(head)-1)

def response(detail,summary):
    return {"valueRanges":[
        {"range":"'"+m.DEST+"'!A1:S2000","values":detail},
        {"range":"'"+m.SUMMARY+"'!A1:M2000","values":summary}]}

class GeneratedPublishTests(unittest.TestCase):
    def test_two_tabs_one_atomic_values_batch_no_clear_or_unowned_columns(self):
        new=[m.HEAD,row(m.HEAD,"synthetic current")]
        sums=[m.SUMHEAD,row(m.SUMHEAD,"2026-12")]
        old=[m.HEAD,row(m.HEAD,"old1"),row(m.HEAD,"old2")]
        with patch.object(m,"api",side_effect=[meta(),response(old,[m.SUMHEAD]),{},response(new,sums)]) as api:
            m.publish_generated(object(),new,sums)
        writes=[c for c in api.call_args_list if c.args[1]=="POST"]
        self.assertEqual(len(writes),1)
        self.assertEqual(writes[0].args[2],"/values:batchUpdate")
        data=writes[0].kwargs["json"]["data"]
        self.assertEqual([r["range"] for r in data],["'"+m.DEST+"'!A1:S3","'"+m.SUMMARY+"'!A1:M2"])
        self.assertEqual(data[0]["values"][-1],[""]*len(m.HEAD))
        self.assertEqual(data[1]["values"],sums)
        self.assertTrue(all(":clear" not in str(c.args) for c in api.call_args_list))

    def test_quota_or_header_mismatch_before_write_preserves_previous_data(self):
        new=[m.HEAD,row(m.HEAD,"synthetic")]
        sums=[m.SUMHEAD]
        for replies,expected in [
            ([meta(),RuntimeError("SHEETS_HTTP_429")],"SHEETS_HTTP_429"),
            ([meta(),response([["unexpected"]],[m.SUMHEAD])],"EXISTING_HEADER_MISMATCH")]:
            with self.subTest(expected=expected), patch.object(m,"api",side_effect=replies) as api:
                with self.assertRaisesRegex(RuntimeError,expected):
                    m.publish_generated(object(),new,sums)
                self.assertTrue(all(c.args[1]=="GET" for c in api.call_args_list))

    def test_ambiguous_post_never_replayed_and_readback_mismatch_holds(self):
        new=[m.HEAD,row(m.HEAD,"new")]
        sums=[m.SUMHEAD]
        before=response([m.HEAD],[m.SUMHEAD])
        for replies,expected in [
            ([meta(),before,RuntimeError("SHEETS_TRANSPORT_POST_ReadTimeout")],"SHEETS_TRANSPORT_POST"),
            ([meta(),before,{},before],"CONTENT_READBACK_MISMATCH")]:
            with self.subTest(expected=expected),patch.object(m,"api",side_effect=replies) as api:
                with self.assertRaisesRegex(RuntimeError,expected):
                    m.publish_generated(object(),new,sums)
                self.assertEqual(sum(c.args[1]=="POST" for c in api.call_args_list),1)

    def test_output_capacity_validated_before_network(self):
        with patch.object(m,"api") as api:
            with self.assertRaisesRegex(RuntimeError,"OUTPUT_SCHEMA_OR_CAPACITY"):
                m.publish_generated(object(),[m.HEAD]+[row(m.HEAD,"x")]*2000,[m.SUMHEAD])
            api.assert_not_called()

if __name__=="__main__":
    unittest.main()
