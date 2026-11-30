import unittest
from statement_cancelled_monthly_audit import audit

MAIL=["ingest_key","message_id","imap_uid","folder","uidvalidity","received_at","from_email","recipient_to","cc","subject","amea_numbers","h_project_numbers","sam_numbers","batch_numbers","fetched_at_utc","direction","in_reply_to"]
INV=["invoice_number","amount_krw","project_id","h_project_number","po_reference","attachment_filename","subject","received_at","imap_uid","ingest_key","validation_status"]
KEY="J001-X209SC123456-Z01"
def cancel(key=KEY,date="2026-11-02T10:00:00+09:00",sender="css@novogene-amea.com"):
    return ["k","m","123","INBOX","42",date,sender,"","","Statement Cancelled – "+key,"","","","","","INBOUND",""]
def invoice(key=KEY,date="2026-09-27T10:00:00+09:00",number="209126000001"):
    return [number,11000,"","","","TAX INVOICE-"+number+"-H209SC123456-PO1-AMEA2026010101-KRW11000.pdf","Notice: Invoice Issued & Statement Confirmed – "+key,date,"42","k","FILENAME_PARSED"]
class CancellationTest(unittest.TestCase):
    def test_original_month_and_other_installment_preserved(self):
        result=audit([MAIL,cancel(),cancel()],[INV,invoice(),invoice(KEY.replace("J001","J003"),number="209126000002")])
        self.assertEqual(result["candidate_adjustments_by_original_month"],{"2026-09":{"invoice_count":1,"candidate_gross_krw":11000,"candidate_net_krw":10000}})
        self.assertEqual(result["official_tax_reversal_proved"],0)
        self.assertEqual(result["business_writes"],0)
    def test_untrusted_and_reissue_are_not_subtracted(self):
        result=audit([MAIL,cancel(sender="other@example.com")],[INV,invoice()])
        self.assertEqual(result["rejected_notices"],1)
        self.assertFalse(result["candidate_adjustments_by_original_month"])
        result=audit([MAIL,cancel()],[INV,invoice(date="2026-11-03T10:00:00+09:00")])
        self.assertEqual(result["ambiguous_keys"],1)
    def test_multiple_invoices_and_unmatched_fail_closed(self):
        result=audit([MAIL,cancel()],[INV,invoice(),invoice(number="209126000002")])
        self.assertEqual(result["ambiguous_keys"],1)
        self.assertFalse(result["candidate_adjustments_by_original_month"])
        self.assertEqual(audit([MAIL,cancel()],[INV])["no_matching_invoice"],1)
    def test_conflicting_duplicate_not_counted(self):
        result=audit([MAIL,cancel()],[INV,invoice(),invoice(date="2026-09-28T10:00:00+09:00")])
        self.assertEqual(result["ambiguous_keys"],1)
if __name__=="__main__":
    unittest.main()
