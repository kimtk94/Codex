"""Regression tests for exact-key sales evidence and receipt candidate boundaries."""
import unittest
from invoice_owner_payment_evidence import build,stats,HEAD

def fixture():
    gaps=[["Invoice Number","Issue Month","Gross KRW (VAT incl)"],
      ["209126000001","2026-10","1100"],
      ["209126000002","UNKNOWN","2200"],
      ["209126000003","2026-10","3300"]]
    qq=[["invoice_number","issued_month","amount_krw","amea_project_id","h_project_id"],
      ["209126000001","2026-10","1100","AMEA2026010101","H209SC26001001"],
      ["209126000002","","2200","AMEA2026010102","H209SC26001002"],
      ["209126000003","2026-10","3300","AMEA2026010103","H209SC26001003"]]
    out=[["CMS Invoice Number","Project Number","Sales","Invoice Amount"],
      ["209126000001","X209SC26001001","Kim Taehoon","1100"],
      ["209126000002","X209SC26001002","Other Sales","2200"]]
    tax=[["CMS Invoice Num","Project Number","Sales","Amount","Quotation Number"],
      ["209126000001","X209SC26001001","Kim Taehoon","1100","AMEA2026010101"]]
    receipts=[["CMS No.","Amount (KRW)","Deposit Date","CMS No. [2]",
        "Amount","Date","CMS No. [3]","Amount [2]","Date [2]"],
      ["209126000002","2200","10-Oct-26","","","","","",""]]
    manifest=[["Source","Source Date","Source ID","Schema"],
      ["Payment Outstanding","2026-10-26","src1","HEADER_MATCHED"],
      ["eTax Invoice","2026-10-26","src2","HEADER_MATCHED"],
      ["Payment Receipt","2026-10-26","src3","HEADER_MATCHED"]]
    return gaps,qq,out,tax,receipts,manifest

class InvoiceOwnerEvidenceTests(unittest.TestCase):
    def test_sales_self_other_and_receipt_exact_amount_are_only_candidates(self):
        rows=build(*fixture())
        self.assertEqual(3,len(rows))
        self.assertEqual(rows[0][6],"SELF_TAGGED_UNCONFIRMED")
        self.assertEqual(rows[1][6],"OTHER_TAGGED_REVIEW")
        self.assertEqual(rows[1][8],"EXACT_AMOUNT_CANDIDATE")
        self.assertEqual(rows[2][6],"NO_FEISHU_SALES_TAG")
        self.assertTrue(all(r[14]=="NOT_VERIFIED" and r[15]=="NOT_VERIFIED"
                            and r[16]=="DO_NOT_AUTO_ADD" for r in rows))
        self.assertEqual(len(HEAD),19)
        self.assertEqual(stats(rows)["owner_certified"],0)
        self.assertEqual(stats(rows)["paid_certified"],0)

    def test_feishu_contract_or_amount_conflict_blocks(self):
        args=list(fixture())
        args[2][1][1]="X209SC999"
        with self.assertRaisesRegex(ValueError,"FEISHU_CONTRACT_CONFLICT"):
            build(*args)
        args=list(fixture())
        args[2][1][3]="999"
        with self.assertRaisesRegex(ValueError,"FEISHU_GROSS_CONFLICT"):
            build(*args)

    def test_invalid_receipt_amount_only_review_not_paid(self):
        args=list(fixture())
        args[4][1][1]="1000"
        rows=build(*args)
        self.assertEqual(rows[1][8],"AMOUNT_CONFLICT_REVIEW")
        self.assertEqual(rows[1][15],"NOT_VERIFIED")

    def test_project_id_quarantine_preserves_key_without_attribution(self):
        args=list(fixture())
        args[1][2][4]=""
        with self.assertRaisesRegex(ValueError,"ORIGINAL_PROJECT_ID_INVALID"):
            build(*args)
        rows=build(*args,quarantine_invalid_project=True)
        self.assertEqual(len(rows),3)
        held=rows[1]
        self.assertEqual(len(held),len(HEAD))
        self.assertEqual(held[0],args[0][2][0])
        self.assertEqual(held[3:5],["",""])
        self.assertEqual(held[6],"PROJECT_ID_INVALID_HOLD")
        self.assertEqual(held[8:11],["NOT_CHECKED",0,"NOT_CHECKED"])
        self.assertEqual(held[14:17],["NOT_VERIFIED","NOT_VERIFIED","DO_NOT_AUTO_ADD"])
        self.assertEqual(stats(rows)["paid_certified"],0)

    def test_diagnostic_main_reads_only_with_readonly_scope(self):
        from invoice_owner_payment_evidence import main
        from unittest.mock import patch,Mock
        import contextlib,io,os
        gaps,qq,out,tax,receipts,manifest=fixture()
        qq[2][4]=""
        session=Mock()
        response=Mock(content=b"x")
        def catalog(specs):
            return {"sheets":[{"properties":{"title":title,"gridProperties":{
                "rowCount":rows,"columnCount":cols}}} for title,rows,cols in specs]}
        response.json.side_effect=[
            catalog([("QQ 2026 Invoice Backfill",3000,12)]),
            {"valueRanges":[{"values":qq}]},
            catalog([("CSS Invoice Gap Review",500,12),("Feishu Latest Outstanding",389,52),
                     ("Feishu Latest eTax",215,52),("Feishu Latest Receipts",576,52),
                     ("Feishu Source Manifest",16,7)]),
            {"valueRanges":[{"values":r} for r in (gaps,out,tax,receipts,manifest)]}]
        session.request.return_value=response
        with patch.dict(os.environ,{"CKD_DRIVE_SA_JSON":"{}"}), patch(
            "google.oauth2.service_account.Credentials.from_service_account_info") as auth, patch(
            "google.auth.transport.requests.AuthorizedSession",return_value=session), contextlib.redirect_stdout(io.StringIO()) as output:
            main(diagnose_only=True)
        self.assertEqual(auth.call_args.kwargs["scopes"],["https://www.googleapis.com/auth/spreadsheets.readonly"])
        self.assertEqual([c.args[0] for c in session.request.call_args_list],["GET"]*4)
        self.assertIn(("ranges","'QQ 2026 Invoice Backfill'!A1:K3000"),
                      session.request.call_args_list[1].kwargs["params"])
        self.assertIn(("ranges","'Feishu Latest eTax'!A1:AI215"),
                      session.request.call_args_list[3].kwargs["params"])
        self.assertIn('"project_id_hold": 1',output.getvalue())
        self.assertNotIn(gaps[2][0],output.getvalue())

    def test_diagnostic_grid_bounds_fail_closed(self):
        from invoice_owner_payment_evidence import diagnostic_ranges
        specs=[("synthetic","AI",35)]
        def catalog(rows, cols):
            return {"sheets":[{"properties":{"title":"synthetic","gridProperties":{
                "rowCount":rows,"columnCount":cols}}}]}
        self.assertEqual(diagnostic_ranges(catalog(215,52),specs),
                         ["'synthetic'!A1:AI215"])
        for source in ({},catalog(0,52),catalog(10001,52),catalog(215,34),
                       catalog(True,52)):
            with self.subTest(source=source):
                with self.assertRaisesRegex(RuntimeError,"DIAGNOSTIC_GRID_UNVERIFIED"):
                    diagnostic_ranges(source,specs)

    def test_extended_amea_format_is_diagnostic_hold_only(self):
        from invoice_owner_payment_evidence import extended_amea_hold_count
        args=list(fixture())
        args[1][2][3]="AMEA2026010102-1"
        with self.assertRaisesRegex(ValueError,"ORIGINAL_PROJECT_ID_INVALID"):
            build(*args)
        rows=build(*args,quarantine_invalid_project=True)
        self.assertEqual(extended_amea_hold_count(rows,args[1]),1)
        self.assertEqual(rows[1][6],"PROJECT_ID_INVALID_HOLD")
        self.assertEqual(rows[1][14:17],["NOT_VERIFIED","NOT_VERIFIED","DO_NOT_AUTO_ADD"])
        self.assertEqual(stats(rows)["revenue_auto_booked"],0)

    def test_quarantine_does_not_bypass_finance_conflict(self):
        args=list(fixture())
        args[2][1][3]="999"
        with self.assertRaisesRegex(ValueError,"FEISHU_GROSS_CONFLICT"):
            build(*args,quarantine_invalid_project=True)

    def test_unvalidated_snapshot_fails_closed(self):
        args=list(fixture())
        args[5][1][3]="MISMATCH"
        with self.assertRaisesRegex(ValueError,"FEISHU_SNAPSHOT_NOT_VALIDATED"):
            build(*args)

    def test_tampered_original_invoice_amount_fails(self):
        args=list(fixture())
        args[1][1][2]="1111"
        with self.assertRaisesRegex(ValueError,"GAP_SOURCE_AMOUNT_DRIFT"):
            build(*args)

    def test_receipt_same_amount_wrong_number_is_not_a_match(self):
        args=list(fixture())
        args[4][1][0]="209126000099"
        rows=build(*args)
        self.assertEqual(rows[1][8],"NO_EXACT_RECEIPT_EVIDENCE")



class SafeDiagnosticFailureTests(unittest.TestCase):
    def test_exact_typed_codes(self):
        from invoice_owner_payment_evidence import safe_failure_code, SAFE_VALUE_FAILURES, SAFE_RUNTIME_FAILURES
        for code in SAFE_VALUE_FAILURES:
            self.assertEqual(safe_failure_code(ValueError(code)), code)
            self.assertEqual(safe_failure_code(RuntimeError(code)), "UNCLASSIFIED_FAILURE")
        for code in SAFE_RUNTIME_FAILURES:
            self.assertEqual(safe_failure_code(RuntimeError(code)), code)
            self.assertEqual(safe_failure_code(ValueError(code)), "UNCLASSIFIED_FAILURE")
        self.assertEqual(safe_failure_code(ValueError("DUPLICATE_GAP_REVIEW")), "DUPLICATE_GAP_REVIEW")
        self.assertEqual(safe_failure_code(RuntimeError("INCOMPLETE_SHEETS_READ")), "INCOMPLETE_SHEETS_READ")

    def test_private_or_untrusted_error_is_redacted(self):
        from invoice_owner_payment_evidence import safe_failure_code
        class ForeignError(ValueError):
            pass
        code = "DUPLICATE_GAP_REVIEW"
        for exc in (ValueError(), ValueError(code, "private"),
                    ValueError(code + " private@example.invalid"),
                    ValueError("https://example.invalid/private"),
                    ValueError({"private": "value"}), ForeignError(code),
                    TypeError(code), ValueError("SOURCE_SCHEMA_PRIVATE"),
                    ValueError("SOURCE_ROW_DRIFT_private@example.invalid")):
            with self.subTest(error_type=type(exc).__name__):
                self.assertEqual(safe_failure_code(exc), "UNCLASSIFIED_FAILURE")


if __name__=="__main__":
    unittest.main()
