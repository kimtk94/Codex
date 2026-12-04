import unittest
from etax_blank_month_tracking_audit import audit,target_set,TRACKING_HEADER,date_hint

ID="123456789012"
ID2="123456789013"
QQ=[["invoice_number","issued_month","amount_krw"],[ID,"",1100]]
EX=[["invoice_number","amount_krw"],[ID,1100]]
ROW=["2026-10-02",ID,"synthetic",1100,"synthetic","20261002-12345678-12345678","ISSUED",""]

class BlankMonthTests(unittest.TestCase):
    def test_dynamic_target(self):
        self.assertEqual(target_set(QQ,EX),{ID:1100})
    def test_conflict_or_duplicate_holds(self):
        for q,e in ((QQ,EX+[[ID,1100]]),(QQ,[[*EX[0]],[ID,1000]]),(QQ+[QQ[1]],EX)):
            with self.assertRaises(ValueError):target_set(q,e)
    def test_candidate_never_official(self):
        r=audit({ID:1100},[list(TRACKING_HEADER),ROW])
        self.assertEqual(r["combined_candidate_only"],1)
        self.assertEqual(r["official_issue_date_proved"],0)
        self.assertEqual(r["revenue_writes"],0)
        self.assertNotIn(ID,str(r))
    def test_shared_cert_cancel_negative_hold(self):
        for other in ([ROW[:1]+[ID2]+ROW[2:]],[]):
            row=ROW.copy()
            if not other:row[7]="cancel marker"
            r=audit({ID:1100},[list(TRACKING_HEADER),row]+other)
            self.assertEqual(r["combined_candidate_only"],0)
        row=ROW.copy();row[6]="NOT ISSUED"
        self.assertEqual(audit({ID:1100},[list(TRACKING_HEADER),row])["combined_candidate_only"],0)
    def test_missing_duplicate_wrong_amount(self):
        r=audit({ID:1100,ID2:1100},[list(TRACKING_HEADER),ROW,ROW])
        self.assertEqual((r["missing"],r["duplicate_id"]),(1,1))
        self.assertEqual(audit({ID:1000},[list(TRACKING_HEADER),ROW])["gross_conflict"],1)
    def test_header_and_date(self):
        with self.assertRaises(ValueError):audit({ID:1100},[["bad"],ROW])
        self.assertIsNone(date_hint("2026-02-30"))
        self.assertIsNone(date_hint("2025-10-01"))
