import unittest
from unittest import mock
from online_project_mirror_audit import compare, read_records

class OnlineMirrorTests(unittest.TestCase):
    def setUp(self):
        self.source = [["Feishu Record ID","Status","Stage"],["r1","Open",""],["r2","Closed","Done"]]
        self.manifest = [["Source"],["Online-Project","2026-11-30","stamp","synthetic",2,"BASE_FIELDS"]]

    def check(self, mirror, manifest=None):
        return compare(self.source, mirror, self.manifest if manifest is None else manifest,
                       "synthetic","2026-11-30")

    def test_reordered_keys_and_trimmed_empty_cells(self):
        r = self.check([self.source[0],self.source[2],["r1","Open"]])
        self.assertEqual(r["state"],"PASS_SNAPSHOT_PROJECTION_ONLY")
        self.assertFalse(r["forecast_authority_verified"])

    def test_changed_missing_and_extra(self):
        r = self.check([self.source[0],["r1","Changed"],["r3","Open"]])
        self.assertEqual((r["changed_cells"],r["missing_records"],r["extra_records"]),(1,1,1))
        self.assertEqual(r["state"],"ONLINE_MIRROR_HOLD")

    def test_duplicate_and_header_shift_block(self):
        for grid in ([self.source[0],self.source[1],self.source[1]],
                     [["Feishu Record ID","Stage","Status"],self.source[1]],
                     [self.source[0],["","Open"]],
                     [self.source[0],["r1","Open","","extra"]]):
            with self.subTest(grid=grid), self.assertRaises(ValueError):
                self.check(grid)

    def test_manifest_count_date_and_source_mismatch(self):
        for i,v in [(1,"2026-11-29"),(3,"wrong"),(4,3),(5,"UNKNOWN")]:
            m = [self.manifest[0][:], self.manifest[1][:]]
            m[1][i] = v
            self.assertEqual(self.check(self.source,m)["state"],"ONLINE_MIRROR_HOLD")


    def test_record_pagination_complete_and_get_only(self):
        pages = [{"items": [{"record_id": "synthetic1"}], "has_more": True, "page_token": "a", "total": 2},
                 {"items": [{"record_id": "synthetic2"}], "has_more": False, "total": 2}]
        with mock.patch("online_project_mirror_audit.q.api", side_effect=pages) as api:
            self.assertEqual(len(read_records("/synthetic", "unused")), 2)
            self.assertEqual(api.call_args_list, [
                mock.call("GET", "/synthetic?page_size=100", "unused", action="online_audit_records"),
                mock.call("GET", "/synthetic?page_size=100&page_token=a", "unused", action="online_audit_records")])

    def test_record_pagination_rejects_partial_or_cyclic_reads(self):
        cases = [
            ([{}], "PAGE_INVALID"),
            ([{"items": [], "has_more": "false"}], "PAGE_INVALID"),
            ([{"items": [], "has_more": True, "page_token": "a"}], "CONTINUATION_INVALID"),
            ([{"items": [{}], "has_more": False, "total": 2}], "TOTAL_MISMATCH"),
            ([{"items": [{}], "has_more": True, "page_token": "a", "total": 2},
              {"items": [{}], "has_more": False, "total": 3}], "TOTAL_INVALID"),
            ([{"items": [{}], "has_more": True, "page_token": "a"},
              {"items": [{}], "has_more": True, "page_token": "a"}], "CONTINUATION_INVALID"),
        ]
        for pages, reason in cases:
            with self.subTest(reason=reason), mock.patch("online_project_mirror_audit.q.api", side_effect=pages) as api:
                with self.assertRaisesRegex(ValueError, "^ONLINE_SOURCE_" + reason + "$"):
                    read_records("/synthetic", "unused")
                self.assertEqual(api.call_count, len(pages))
