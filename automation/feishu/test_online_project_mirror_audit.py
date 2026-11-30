import unittest
from online_project_mirror_audit import compare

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
