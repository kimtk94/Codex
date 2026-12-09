"""Synthetic header/readback parity; no customer records."""
import copy
import unittest
from unittest.mock import patch
import quote_header_live_readback as a
import quote_process_amount as q
import weekly_quote_review as w
from test_quote_process_amount import header_fixture,upload_fixture,NOW

class HeaderReadbackTests(unittest.TestCase):
    def sample(self):
        source=header_fixture()
        source["Quote Approval Dedup"][0]["AMEA Quotation ID"]="AMEA2026110101"
        return source,[{"fields":row} for row in w.review_rows(source,now=NOW)]

    def test_exact_latest_and_header_matches(self):
        source,records=self.sample()
        result=a.compare(source,records,NOW)
        self.assertEqual(result["latest"],1)
        self.assertEqual(result["header_rows"],1)
        self.assertEqual(result["matches"]["HEADER_EXACT"],1)
        self.assertEqual(result["issues"],{})

    def test_missing_name_amount_or_version_are_reported(self):
        source,records=self.sample()
        row=records[0]["fields"]
        row[w.REPORT_NAME_FIELD]=""
        row["참고 금액 K USD"]=99
        row[w.VERSION_FIELD]="SUPERSEDED"
        result=a.compare(source,records,NOW)
        self.assertEqual(result["issues"]["APPROVAL_VERSION_MISMATCH"],1)
        self.assertEqual(result["issues"]["QUOTATION_NAME_MISMATCH"],1)
        self.assertEqual(result["issues"]["DISCOUNTED_AMOUNT_MISMATCH"],1)

    def test_user_upload_exact_parity_and_separate_origin(self):
        source=upload_fixture()
        source["Quote Approval Dedup"][0]["AMEA Quotation ID"]="AMEA2026110101"
        records=[{"fields":r} for r in w.review_rows(source,now=NOW)]
        result=a.compare(source,records,NOW)
        self.assertEqual(result["header_origin"],"USER_UPLOAD")
        self.assertEqual(result["matches"]["HEADER_EXACT"],1)
        self.assertEqual(result["issues"],{})

    def test_missing_report_distinct_from_explicit_zero(self):
        source=header_fixture(price="0")
        source["Quote Approval Dedup"][0]["AMEA Quotation ID"]="AMEA2026110101"
        records=[{"fields":r} for r in w.review_rows(source,now=NOW)]
        result=a.compare(source,records,NOW)
        self.assertEqual(result["matches"]["MATCHED_ACTIVE_ZERO_USD"],1)
        self.assertEqual(result["issues"],{})
        del source[q.HEADER_TAB]
        held=a.compare(source,records,NOW)
        self.assertEqual(held["header_state"],"HEADER_CONTENT_OR_COUNT_MISMATCH")
        self.assertEqual(held["issues"]["UNVERIFIED_NAME_PRESENT"],1)

if __name__=="__main__":unittest.main()
