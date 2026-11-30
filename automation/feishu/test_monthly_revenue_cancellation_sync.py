import unittest
from monthly_revenue_cancellation_sync import INPUT,project,MANAGEMENT,CANDIDATE
from monthly_revenue_canonical import RevenueEvidenceError

class CancellationManagementTests(unittest.TestCase):
    def setUp(self):
        self.canonical=[{"Month":"2026-10","Invoice Count":2,
                         "Tax Invoice KRW Incl VAT":3300,"Net Revenue KRW Ex VAT":3000}]
        self.row=dict(zip(INPUT,["2026-10","2","3300","3000","1","1100","1000",
                                 "1","2200","2000",MANAGEMENT,"2026-11-30 20:30:18 KST"]))
        self.candidate=dict(zip(INPUT,["2026-09","","","","1","1100","1000",
                                       "","","",CANDIDATE,"2026-11-30 20:30:18 KST"]))
    def test_management_and_candidate_remain_distinct(self):
        result=project([self.row,self.candidate],self.canonical)
        self.assertIsNone(result[0]["Adjusted Net Revenue KRW"])
        self.assertEqual(result[0]["Cancellation Net Revenue KRW"],1000)
        self.assertEqual(result[1]["Adjusted Net Revenue KRW"],2000)
    def test_wrong_baseline_adjustment_or_vat_blocks(self):
        for col,val in ((2,"3400"),(9,"1999"),(6,"1100"),(10,"TAX_REVERSED")):
            with self.subTest(col=col),self.assertRaises(RevenueEvidenceError):
                project([{**self.row,INPUT[col]:val}],self.canonical)
    def test_duplicate_missing_or_invented_baseline_blocks(self):
        for rows in ([self.row,self.row],[self.candidate],
                     [self.row,{**self.candidate,INPUT[9]:"0"}]):
            with self.assertRaises(RevenueEvidenceError):
                project(rows,self.canonical)
    def test_zero_cancel_month_preserved(self):
        row={**self.row,**dict(zip(INPUT[4:10],["0","0","0","2","3300","3000"]))}
        self.assertEqual(project([row],self.canonical)[0]["Adjusted Net Revenue KRW"],3000)
