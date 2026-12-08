import copy
import unittest
from annual_revenue_dashboard_preview import preview, BASE_HEADER, BASE_NET, SERVICE_HEADER, SERVICE_NET, NET_HEADER

A = "209126000001"
B = "209126000002"
C = "209126000003"

def legacy_row(key, month, gross, net, base=True):
    row = [""] * (14 if base else 11)
    row[0], row[1] = key, month
    row[3 if base else 5] = str(gross)
    row[13 if base else 10] = str(net)
    return row

def extract_row(key, month, amount):
    return [key, str(amount), "", "", "", "TAX INVOICE-" + key +
            "-H12345-PO1-AMEA1234567-KRW" + str(amount) + ".pdf",
            "Notice: Invoice Issued & Statement Confirmed", month+"-15T12:00:00+09:00",
            "1", "", "FILENAME_PARSED", ""]

def fixture():
    base_head = BASE_HEADER + [""] * 9 + [BASE_NET]
    service_head = SERVICE_HEADER + [""] * 4 + [SERVICE_NET]
    base = [base_head, legacy_row(A, "2026-09", 110, 100),
            legacy_row(B, "2026-10", 220, 200)]
    service = [service_head, legacy_row(A, "2026-09", 110, 100, False),
               legacy_row(B, "2026-10", 220, 200, False)]
    extract = [["invoice_number"], extract_row(B, "2026-10", 220),
               extract_row(C, "2026-11", 330)]
    life = [["Month", "Actual Invoice KRW", "Pending Verified KRW", "Forecast KRW",
             "Combined KRW (verified + estimate)", "Invoice Count"],
            ["2026-10", 220, 0, 0, 220, 1], ["2026-11", 330, 0, 0, 330, 1]]
    net = [NET_HEADER, ["2026-10", 220, 200, "0", 1], ["2026-11", 330, 300, "0", 1]]
    return [base, service, extract, life, net]

class PreviewTests(unittest.TestCase):
    def test_bridge_no_double_count(self):
        report = preview(*fixture())
        self.assertEqual(report["annual_candidate"], {"count": 3, "gross_krw": 660, "net_krw": 600})
        self.assertEqual(report["missing_service_candidates"]["count"], 1)
        self.assertFalse(report["annual_completeness_proved"])
        self.assertFalse(report["official_issue_date_proved"])
        self.assertEqual(report["target_writes"], 0)

    def test_exclude_other_year(self):
        args = fixture()
        args[1].append(legacy_row("old", "2025-12", 110, 100, False))
        report = preview(*args)
        self.assertEqual(report["old_service_other_years"]["count"], 1)
        self.assertEqual(report["annual_candidate"]["count"], 3)

    def test_cross_period_conflict(self):
        args = fixture()
        args[0][1][0] = B
        args[1][1][0] = B
        with self.assertRaises(ValueError):
            preview(*args)

    def test_canonical_net_mismatch(self):
        args = fixture()
        args[4][1][2] = 201
        with self.assertRaisesRegex(ValueError, "CANONICAL_NET_PARITY"):
            preview(*args)

    def test_legacy_recent_mismatch(self):
        args = fixture()
        args[1][2][5], args[1][2][10] = "110", "100"
        with self.assertRaisesRegex(ValueError, "LEGACY_RECENT"):
            preview(*args)

    def test_prior_scope_mismatch(self):
        args = fixture()
        args[1].pop(1)
        with self.assertRaisesRegex(ValueError, "PRIOR_BASE_SERVICE"):
            preview(*args)

    def test_duplicate_extract(self):
        args = fixture()
        args[2].append(copy.deepcopy(args[2][1]))
        with self.assertRaisesRegex(ValueError, "DUPLICATE_RECENT"):
            preview(*args)

if __name__ == "__main__":
    unittest.main()
