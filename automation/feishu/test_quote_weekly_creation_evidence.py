import copy
import hashlib
import json
import unittest
from unittest.mock import Mock,patch

import quote_weekly_creation_evidence as c
import quote_weekly_source_parity as parity
from global_relationship_coverage import quote18

Q1="QID-2026-11-27-000001"
Q2="QID-2026-11-20-000002"
ID1="a0P123456789012"
ID2="a0P123456789013"
W="2026-11-27 ~ 2026-12-03"


def receipt(detail):
    headers,rows=detail[0],detail[1:]
    return [["Entity","Source Received KST","Ingest Checked KST","Rows","Unique IDs",
             "Duplicate IDs","Missing IDs","Content SHA256","State","Source Kind"],
            ["Quotation","2026-12-02 17:00:09 KST","2026-12-02 17:15:09 KST",
             str(len(rows)),str(len({r[0] for r in rows})),
             str(len(rows)-len({r[0] for r in rows})),"0",
             hashlib.sha256(json.dumps([headers,rows],ensure_ascii=False,
                               separators=(",",":")).encode()).hexdigest(),
             "STAGED_NOT_PROMOTED","QQ IMAP"]]


def fixture():
    weekly=[parity.HEAD_WEEK,["2026-11-27","2026-12-03","basis","0","0","0","2","1"],
            ["2026-11-20","2026-11-26","basis","0","0","0"]]
    approvals=[parity.HEAD_APPROVAL,
               ["2026-11-28 10:00:00","",Q1,ID1,"APPROVED_TEXT",W],
               ["2026-11-29","",Q2,quote18(ID2),"APPROVED_TEXT",W]]
    detail=[["SFDC Quotation ID","Created Date"],[Q1,"11/27/2026"],
            [Q1,"2026-11-27"],[Q2,"11/20/2026"]]
    headers=[["AMEA Quotation ID","Salesforce Record ID"],[Q1,quote18(ID1)],[Q2,ID2]]
    return [weekly,approvals,detail,receipt(detail),headers]


def summarize(data):
    data[3]=receipt(data[2])
    return c.summarize(*data)


class CreationTests(unittest.TestCase):
    def test_exact_unique_id_and_consistent_date(self):
        out=summarize(fixture())
        self.assertEqual(out["approval_observations"],2)
        self.assertEqual(out["approval_states"]["SAME_WEEK_REPORT_DATE"],1)
        self.assertEqual(out["approval_states"]["EARLIER_WEEK_REPORT_DATE"],1)
        self.assertEqual(out["week_states"]["H_REPORT_DATE_PARITY"],1)
        self.assertEqual(out["week_states"]["NO_APPROVAL_EVIDENCE"],1)
        self.assertEqual(out["full_parity_approved_members"],2)
        self.assertEqual(out["full_parity_same_week_members"],1)
        self.assertFalse(out["live_sfdc_created_date_verified"])
        self.assertEqual(out["target_writes"],0)
        for identifier in (Q1,Q2,ID1,ID2):
            self.assertNotIn(identifier,json.dumps(out))

    def test_partial_detail_never_compares_h_or_imputes_zero(self):
        d=fixture();d[2].pop()
        out=summarize(d)
        self.assertEqual(out["approval_states"]["DETAIL_ROWS_MISSING"],1)
        self.assertEqual(out["week_states"]["DETAIL_COVERAGE_INCOMPLETE"],1)
        self.assertEqual(out["full_parity_approved_members"],0)

    def test_missing_and_conflicting_detail_dates(self):
        for value,state in (("","DETAIL_DATE_MISSING_OR_INVALID"),
                            ("11/26/2026","DETAIL_DATE_CONFLICT"),
                            ("garbage","DETAIL_DATE_MISSING_OR_INVALID")):
            d=fixture();d[2][2][1]=value
            self.assertEqual(summarize(d)["approval_states"][state],1)

    def test_future_creation_or_qid_literal_not_used_as_date(self):
        d=fixture();d[2][1][1]=d[2][2][1]="12/01/2026"
        self.assertEqual(summarize(d)["approval_states"]["CREATED_AFTER_APPROVAL_OR_RECEIPT"],1)
        d=fixture();d[2][1][1]=d[2][2][1]=""
        self.assertEqual(summarize(d)["approval_states"]["DETAIL_DATE_MISSING_OR_INVALID"],1)

    def test_ambiguous_header_and_approval_qid_conflict(self):
        d=fixture();d[4].append([Q1,quote18(ID2)])
        self.assertEqual(summarize(d)["approval_states"]["HEADER_ID_OR_QID_AMBIGUOUS"],2)
        d=fixture();d[1][1][2]=Q2
        self.assertEqual(summarize(d)["approval_states"]["APPROVAL_QID_CONFLICT"],1)
        d=fixture();d[4].pop()
        self.assertEqual(summarize(d)["approval_states"]["HEADER_ID_MISSING"],1)

    def test_id_aliases_and_wrong_week_stay_review(self):
        d=fixture();r=copy.deepcopy(d[1][1]);r[3]=quote18(ID1)
        d[1].append(r);d[0][1][6]="3"
        self.assertEqual(summarize(d)["approval_states"]["ID_ALIAS_OR_WEEK_CONFLICT"],2)
        d=fixture();d[1][1][0]="2026-11-26"
        self.assertEqual(summarize(d)["approval_states"]["APPROVAL_DATE_REVIEW"],1)
        d=fixture();d[1][1][3]="bad_id"
        self.assertEqual(summarize(d)["approval_states"]["ID_FORMAT_REVIEW"],1)

    def test_complete_week_h_mismatch_and_missing(self):
        d=fixture();d[0][1][7]="2"
        self.assertEqual(summarize(d)["week_states"]["H_SOURCE_INVALID_OR_MISMATCH"],1)
        d[0][1][7]=""
        self.assertEqual(summarize(d)["week_states"]["H_SOURCE_MISSING"],1)

    def test_approval_date_diagnostics_do_not_relax_parser(self):
        for raw,state in (("","APPROVAL_DATE_EMPTY"),
                          ("11/28/2026","APPROVAL_DATE_NON_ISO_FORMAT"),
                          ("2026-11-28 10:00","APPROVAL_DATE_ISO_DATETIME_VARIANT"),
                          ("2026-02-30","APPROVAL_DATE_INVALID"),
                          ("2026-11-26","APPROVAL_DATE_OUTSIDE_WEEK")):
            with self.subTest(raw=raw):
                d=fixture();d[1][1][0]=raw
                out=summarize(d)
                self.assertEqual(out["approval_states"]["APPROVAL_DATE_REVIEW"],1)
                self.assertEqual(out["approval_date_reasons"][state],1)
                self.assertEqual(out["approval_date_primary_reasons"][state],1)
                self.assertEqual(sum(out["approval_date_primary_reasons"].values()),1)
                self.assertEqual(out["week_states"]["DETAIL_COVERAGE_INCOMPLETE"],1)
                self.assertNotIn(ID1,json.dumps(out))

    def test_single_digit_hour_shadow_does_not_change_official_counts(self):
        d=fixture()
        d[1][1][0]="2026-11-28 9:00:00"
        baseline=summarize(d)
        before=copy.deepcopy(d)
        shadow=c.shadow_one_digit_hour(*d,baseline)
        self.assertEqual(shadow["normalized_rows"],1)
        self.assertEqual(shadow["approval_review_reduction"],1)
        self.assertEqual(shadow["additional_date_covered"],1)
        self.assertEqual(shadow["week_states"]["H_REPORT_DATE_PARITY"],1)
        self.assertEqual(baseline["approval_states"]["APPROVAL_DATE_REVIEW"],1)
        self.assertEqual(d,before)
        self.assertTrue(shadow["official_counts_unchanged"])
        self.assertFalse(shadow["source_cell_type_attested"])
        self.assertFalse(shadow["live_sfdc_created_date_verified"])
        self.assertEqual(shadow["target_writes"],0)
        for identifier in (Q1,Q2,ID1,ID2):
            self.assertNotIn(identifier,json.dumps(shadow))

    def test_hour_shadow_rejects_invalid_outside_week_or_offset_and_keeps_identity_gates(self):
        for raw in ("2026-11-26 9:00:00","2026-11-28 9:60:00",
                    "2026-11-28 9:00:00+09:00","2026-11-28 9:00",
                    "2026-11-28T9:00:00","2026-02-30 9:00:00"):
            with self.subTest(raw=raw):
                d=fixture();d[1][1][0]=raw
                base=summarize(d)
                shadow=c.shadow_one_digit_hour(*d,base)
                self.assertEqual(shadow["normalized_rows"],0)
                self.assertEqual(shadow["additional_date_covered"],0)
        d=fixture();d[1][1][0]="2026-11-28 9:00:00";d[4].pop(1)
        base=summarize(d)
        shadow=c.shadow_one_digit_hour(*d,base)
        self.assertEqual(shadow["normalized_rows"],1)
        self.assertEqual(shadow["approval_states"]["HEADER_ID_MISSING"],1)
        self.assertEqual(shadow["additional_date_covered"],0)

    def test_explicit_qid_shadow_restores_only_counterfactual_coverage(self):
        d=fixture();d[4].pop();d[1][2][0]="2026-11-29 9:00:00"
        base=summarize(d)
        before=copy.deepcopy(d)
        out=c.shadow_explicit_qid(*d,base)
        self.assertEqual(out["claim_states"],{"EXPLICIT_QID_HEADER_CANDIDATE":1})
        self.assertEqual(out["additional_date_covered_vs_hour"],1)
        self.assertEqual(out["week_states"]["H_REPORT_DATE_PARITY"],1)
        self.assertEqual(base["week_states"]["DETAIL_COVERAGE_INCOMPLETE"],1)
        self.assertEqual(d,before)
        self.assertFalse(out["native_object_header_certified"])
        self.assertTrue(out["official_counts_unchanged"])
        self.assertEqual(out["target_writes"],0)
        for private in (Q1,Q2,ID1,ID2):
            self.assertNotIn(private,json.dumps(out))

    def test_explicit_qid_shadow_refuses_collisions_and_invalid_existing_header(self):
        d=fixture();d[4].pop();d[1][2][2]=Q1
        base=summarize(d);out=c.shadow_explicit_qid(*d,base)
        self.assertEqual(out["claim_states"]["QID_CLAIM_CONFLICT"],1)
        self.assertEqual(out["additional_date_covered_vs_hour"],0)
        d=fixture();d[4].pop();d[1][2][1]="QID-2026-11-20-999999"
        base=summarize(d);out=c.shadow_explicit_qid(*d,base)
        self.assertEqual(out["claim_states"]["QID_MISSING_OR_AMBIGUOUS"],1)
        d=fixture();d[4][2][1]=quote18(ID2)[:15]+"999"
        base=summarize(d);out=c.shadow_explicit_qid(*d,base)
        self.assertEqual(out["additional_date_covered_vs_hour"],0)
        self.assertEqual(out["claim_states"],{})

    def test_explicit_qid_shadow_keeps_date_and_receipt_gates(self):
        d=fixture();d[4].pop();d[2][-1][1]="12/01/2026"
        base=summarize(d);out=c.shadow_explicit_qid(*d,base)
        self.assertEqual(out["additional_date_covered_vs_hour"],0)
        self.assertEqual(out["approval_states"]["CREATED_AFTER_APPROVAL_OR_RECEIPT"],1)
        d=fixture();d[4].pop();base=summarize(d);d[2][-1][1]="11/19/2026"
        with self.assertRaisesRegex(c.ReportSourceError,"HASH_MISMATCH"):
            c.shadow_explicit_qid(*d,base)

    def test_css_source_comparison_localizes_boundary_without_changing_counts(self):
        d=fixture()
        legacy=[["salesforce_record_id","quotation_created_date"],
                [ID1,"2026-11-26"],[quote18(ID2),"2026-11-19"]]
        auto=[["salesforce_record_id","quotation_created_date","approval_evidence"]]
        out=c.compare_css_creation_sources(*d,legacy,auto)
        self.assertEqual(out["source_date_states"],{"DATE_DIFFERENT":2})
        self.assertEqual(out["difference_directions"],{"PLUS_ONE_DAY":2})
        self.assertEqual(out["individual_membership_differences"],1)
        self.assertEqual(out["net_change_weeks"],[{"week_start":"2026-11-27",
                         "members":2,"css_same_week":0,"report_same_week":1,
                         "membership_differences":1}])
        self.assertFalse(out["timezone_cause_certified"])
        self.assertTrue(out["official_counts_unchanged"])
        self.assertEqual(out["target_writes"],0)
        for private in (Q1,Q2,ID1,ID2):
            self.assertNotIn(private,json.dumps(out))

    def test_css_source_comparison_preserves_raw_ids_and_auto_evidence_filter(self):
        d=fixture()
        legacy=[["salesforce_record_id","quotation_created_date"],
                [quote18(ID1),"2026-11-27"],[quote18(ID2),"2026-11-20"]]
        auto=[["salesforce_record_id","quotation_created_date","approval_evidence"],
              [ID1,"2026-11-27","UNVERIFIED"]]
        out=c.compare_css_creation_sources(*d,legacy,auto)
        self.assertEqual(out["source_date_states"],{"CSS_DATE_MISSING":1,"DATE_EQUAL":1})
        self.assertEqual(out["week_states"],{"CSS_INCOMPLETE":1})
        auto.append([ID1,"2026-11-27","APPROVED_TEXT"])
        out=c.compare_css_creation_sources(*d,legacy,auto)
        self.assertEqual(out["source_date_states"],{"DATE_EQUAL":2})
        auto.append([ID1,"2026-11-26","APPROVED_TEXT"])
        out=c.compare_css_creation_sources(*d,legacy,auto)
        self.assertEqual(out["source_date_states"]["CSS_DATE_CONFLICT"],1)

    def test_css_source_comparison_refuses_uncovered_report(self):
        d=fixture();d[2].pop();d[3]=receipt(d[2])
        with self.assertRaisesRegex(c.CreationAuditError,"DETAIL_INCOMPLETE"):
            c.compare_css_creation_sources(*d,[],[])

    def test_date_reasons_overlap_but_primary_counts_once(self):
        d=fixture()
        d[1][1][0]=""
        row=copy.deepcopy(d[1][1]);row[0]="2026-11-26"
        d[1].append(row)
        out=summarize(d)
        self.assertEqual(out["approval_date_reasons"]["APPROVAL_DATE_EMPTY"],1)
        self.assertEqual(out["approval_date_reasons"]["APPROVAL_DATE_OUTSIDE_WEEK"],1)
        self.assertEqual(sum(out["approval_date_reasons"].values()),2)
        self.assertEqual(sum(out["approval_date_primary_reasons"].values()),1)
        self.assertEqual(out["approval_states"]["APPROVAL_DATE_REVIEW"],1)

    def test_explicit_approval_qid_column_conflict_holds(self):
        d=fixture();d[1][1][1]=Q2
        self.assertEqual(summarize(d)["approval_states"]["APPROVAL_QID_CONFLICT"],1)
        d=fixture();d[1][1][1]="AMEA2026000001"
        self.assertEqual(summarize(d)["approval_states"]["SAME_WEEK_REPORT_DATE"],1)

    def test_mismatch_details_are_aggregate_and_bounded_to_complete_week(self):
        d=fixture();d[0][1][7]="2"
        out=summarize(d)
        self.assertEqual(out["complete_mismatch_weeks"],[{
            "week_start":"2026-11-27","week_end":"2026-12-03",
            "approved_members":2,"report_same_week":1,"source_h":2,
            "delta_report_minus_h":-1}])
        self.assertNotIn(ID1,json.dumps(out))
        self.assertNotIn(Q1,json.dumps(out))
        d[0][1][7]="private-invalid-cell"
        out=summarize(d)
        self.assertIsNone(out["complete_mismatch_weeks"][0]["source_h"])
        self.assertNotIn("private-invalid-cell",json.dumps(out))
        d[2].pop()
        self.assertEqual(summarize(d)["complete_mismatch_weeks"],[])

    def test_receipt_digest_must_match(self):
        d=fixture();d[2][1][1]="11/26/2026"
        with self.assertRaisesRegex(c.ReportSourceError,"HASH_MISMATCH"):
            c.summarize(*d)

    def test_repeated_snapshot_drift_holds(self):
        d=fixture();new=copy.deepcopy(d);new[0][1][7]="2"
        with patch.object(c,"observe",side_effect=[({},d),({},new)]):
            with self.assertRaisesRegex(c.CreationAuditError,"REPEATED_SNAPSHOT_CHANGED"):
                c.run(Mock())

    def test_exact_dynamic_grid_range_binding_and_change(self):
        data=fixture()
        cat={tab:(i,120+i,26) for i,(tab,_,_) in enumerate(c.SPECS)}
        ranges=[{"range":"'"+tab+"'!A1:"+col+str(cat[tab][1]),"majorDimension":"ROWS","values":rows}
                for (tab,col,_),rows in zip(c.SPECS,data)]
        session=Mock()
        session.get.return_value.ok=True
        session.get.return_value.json.return_value={"spreadsheetId":parity.SHEET,"valueRanges":ranges}
        with patch.object(c,"catalog",side_effect=[cat,cat]):
            self.assertEqual(c.observe(session),(cat,data))
        wrong=copy.deepcopy(cat);wrong[c.LINE_TAB]=(2,999,26)
        with patch.object(c,"catalog",side_effect=[cat,wrong]):
            with self.assertRaisesRegex(c.CreationAuditError,"GRID_CHANGED"):c.observe(session)
        ranges[2]["range"]="'wrong'!A1:Y122"
        with patch.object(c,"catalog",return_value=cat):
            with self.assertRaisesRegex(c.CreationAuditError,"BATCH_RANGE"):c.observe(session)

    def bridge_fixture(self):
        detail=[["SFDC Quotation ID","Created Date","Opportunity ID","Active",
                 "Account Name: Account Name","Contact Name: Full Name"],
                [Q1,"11/27/2026","OPP-1","1","Account A","Contact A"],
                [Q2,"11/20/2026","OPP-2","0","Account B","Contact B"]]
        opp=[["Opportunity ID","Stage"],["OPP-1","Closed Won"]]
        verified=[["Quotation ID","Opportunity ID","Opportunity Stage","Quote Active (report only)",
                   "Quote Process Rows","Relation State"],
                  [Q1,"OPP-1","Closed Won","1","1","QUOTE_OPPORTUNITY_ID_VERIFIED_NOT_REVENUE"]]
        review=[["Quotation ID","Quote Process Rows","Distinct Opportunity IDs",
                 "Opportunity ID Missing Rows","Opportunity IDs Not In Export","Reason","Review State"],
                [Q2,"1","1","0","1","OPPORTUNITY_NOT_IN_EXPORT","NEEDS_REVIEW"]]
        bridge=[["Quotation ID","Opportunity ID","SFDC Stage","Quote Active","Account",
                 "Customer Contact","Quote Created","Match QC"],
                [Q1,"OPP-1","Closed Won","1","Account A","Contact A","2026-11-26","LINKED"]]
        audit=receipt(detail)
        audit.append(["Opportunities","2026-12-02 17:00:08 KST","2026-12-02 17:15:09 KST",
                      "1","1","0","0",hashlib.sha256(json.dumps([opp[0],opp[1:]],ensure_ascii=False,
                      separators=(",",":")).encode()).hexdigest(),
                      "STAGED_NOT_PROMOTED","QQ IMAP"])
        headers=[["AMEA Quotation ID","Salesforce Record ID"],[Q1,quote18(ID1)]]
        return [detail,audit,opp,verified,review,bridge,headers]

    def test_bridge_preview_keeps_review_and_date_only_separate(self):
        d=self.bridge_fixture()
        out=c.bridge_preview(*d)
        self.assertEqual(out["populations"],{"EXISTING_VERIFIED":1,"MISSING_REVIEW":1})
        self.assertEqual(out["candidate_classes"],{"EXISTING_VERIFIED_DATE_ONLY":1,"MISSING_HOLD":1})
        self.assertEqual(out["field_drift"],{"VERIFIED:Quote Created":1})
        self.assertTrue(out["quote_receipt_hash_verified"])
        self.assertTrue(out["opportunity_receipt_hash_verified"])
        self.assertEqual(out["native_object_header_states"],
                         {"EXISTING_VERIFIED:EXACT_OBJECT_HEADER":1,"MISSING_REVIEW:HEADER_REVIEW":1})
        self.assertEqual(out["date_period_changes"],{"DATE_CHANGED":1,"WEEK_CHANGED":1})
        self.assertFalse(out["apply_authorized"])
        self.assertEqual(out["target_writes"],0)
        for private in (Q1,Q2,"Contact A","Account B","OPP-1"):
            self.assertNotIn(private,json.dumps(out))

    def test_date_change_diagnostics_distinguish_swap_day_and_qid(self):
        from datetime import date
        a=date(2026,3,8);b=date(2026,8,3)
        self.assertEqual(c.date_change_reason(a,b),"MONTH_DAY_SWAP_CANDIDATE")
        self.assertEqual(c.date_change_reason(a,date(2026,3,9)),"PLUS_ONE_DAY")
        self.assertEqual(c.date_change_reason(b,a),"MONTH_DAY_SWAP_CANDIDATE")
        self.assertEqual(c.date_change_reason(None,b),"PREVIOUS_INVALID")
        self.assertEqual(c.date_change_reason(a,date(2026,7,1)),"OTHER_FORWARD")
        self.assertEqual(c.qid_date_alignment(a,b,"QID-2026-03-08-123456"),"PREVIOUS_ONLY")
        self.assertEqual(c.qid_date_alignment(a,b,"QID-2026-08-03-123456"),"REPORT_ONLY")
        self.assertEqual(c.qid_date_alignment(a,b,"QID-2026-02-30-123456"),"QID_DAY_UNAVAILABLE")
        out=c.bridge_preview(*self.bridge_fixture())
        self.assertEqual(sum(out["date_change_reasons"].values()),1)
        self.assertEqual(sum(out["date_qid_alignment"].values()),1)

    def test_date_only_readback_requires_native_evidence_and_exact_preservation(self):
        d=self.bridge_fixture()
        q="QID-2026-03-08-000001"
        for table in d:
            for row in table:
                for i,value in enumerate(row):
                    if value==Q1:row[i]=q
        d[0][1][1]="03/08/2026"
        d[1]=receipt(d[0])+[d[1][-1]]
        d[5][1][6]="2026-08-03"
        after=copy.deepcopy(d)
        after[5][1][6]="2026-03-08"
        native=[["Quotation ID","Salesforce Record ID","CreatedDate UTC"],
                [q,quote18(ID1),"2026-03-07T18:00:00Z"]]
        out=c.verify_bridge_date_only_readback(d,after,native,1)
        self.assertEqual(out["changed_dates"],1)
        self.assertFalse(out["native_source_authenticated"])
        self.assertFalse(out["formula_preservation_verified"])
        for mutation,reason in (
            (lambda a,n:a[5][1].__setitem__(2,"Changed Stage"),"NONDATE_CHANGED"),
            (lambda a,n:a[5][1].__setitem__(6,"2026-03-09"),"WRONG_DATE"),
            (lambda a,n:a[5].pop(),"ROW_SHAPE"),
            (lambda a,n:a[0][1].__setitem__(3,"0"),"REFERENCE_CHANGED"),
            (lambda a,n:n.pop(),"NATIVE_INCOMPLETE"),
            (lambda a,n:n.append(n[-1][:]),"NATIVE_SCOPE"),
            (lambda a,n:n[1].__setitem__(1,quote18(ID2)),"NATIVE_ID_OR_TIME"),
            (lambda a,n:n[1].__setitem__(2,"2026-03-08T18:00:00Z"),"NATIVE_KST_MISMATCH")):
            a,n=copy.deepcopy(after),copy.deepcopy(native)
            mutation(a,n)
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(c.CreationAuditError,reason):
                    c.verify_bridge_date_only_readback(d,a,n,1)

    def test_bridge_preview_holds_non_date_drift_and_ambiguous_group(self):
        d=self.bridge_fixture();d[5][1][2]="Old Stage"
        out=c.bridge_preview(*d)
        self.assertEqual(out["candidate_classes"]["EXISTING_OTHER_REVIEW"],1)
        self.assertNotIn("EXISTING_VERIFIED_DATE_ONLY",out["candidate_classes"])
        d=self.bridge_fixture();row=list(d[0][1]);row[-1]="Other Contact";d[0].append(row)
        d[1]=receipt(d[0])+[d[1][-1]];d[3][1][4]="2"
        out=c.bridge_preview(*d)
        self.assertEqual(out["field_ambiguity"]["VERIFIED:Customer Contact"],1)
        self.assertNotIn("EXISTING_VERIFIED_DATE_ONLY",out["candidate_classes"])

    def test_bridge_preview_requires_opportunity_receipt_and_unique_object_header(self):
        for mutation,reason in (
            (lambda d:d[2][1].__setitem__(1,"Changed Stage"),"RECEIPT_HASH"),
            (lambda d:d[1].pop(),"RECEIPT_UNIQUE"),
            (lambda d:d[1][-1].__setitem__(3,"2"),"RECEIPT_COUNTS"),
            (lambda d:d[1][-1].__setitem__(8,"UNVERIFIED"),"RECEIPT_STATE"),
            (lambda d:d[1][-1].__setitem__(2,"2026-12-01 17:00:00 KST"),"RECEIPT_TIME")):
            with self.subTest(reason=reason):
                d=self.bridge_fixture();mutation(d)
                with self.assertRaisesRegex(c.CreationAuditError,reason):
                    c.bridge_preview(*d)
        d=self.bridge_fixture();d[-1].append([Q2,quote18(ID1)])
        out=c.bridge_preview(*d)
        self.assertEqual(out["native_object_header_states"]["EXISTING_VERIFIED:HEADER_REVIEW"],1)
        self.assertNotIn("EXISTING_VERIFIED_DATE_ONLY",out["candidate_classes"])
        d=self.bridge_fixture();d[5].pop()
        d[-1].pop()
        out=c.bridge_preview(*d)
        self.assertEqual(out["candidate_classes"]["MISSING_VERIFIED_HEADER_REVIEW"],1)
        self.assertNotIn("MISSING_VERIFIED_ALL_FIELDS_READY",out["candidate_classes"])

    def test_bridge_preview_rejects_bad_receipt_classification_and_old_only(self):
        d=self.bridge_fixture();d[0][1][1]="11/26/2026"
        with self.assertRaisesRegex(c.ReportSourceError,"HASH_MISMATCH"):c.bridge_preview(*d)
        d=self.bridge_fixture();d[4][1][5]="OTHER"
        with self.assertRaisesRegex(c.CreationAuditError,"REVIEW_VALUE_MISMATCH"):c.bridge_preview(*d)
        d=self.bridge_fixture();d[5].append(["QID-2026-11-29-999999","","","","","","",""])
        with self.assertRaisesRegex(c.CreationAuditError,"OLD_ONLY_REVIEW"):c.bridge_preview(*d)
        d=self.bridge_fixture();d[5].append([Q2,"OPP-2","","0","Account B","Contact B","2026-11-20","LINKED"])
        with self.assertRaisesRegex(c.CreationAuditError,"REVIEW_PREVIOUSLY_LINKED"):c.bridge_preview(*d)

    def test_catalog_refuses_unbounded_or_duplicate_sheet(self):
        rows=[{"properties":{"title":tab,"sheetId":i,
                             "gridProperties":{"rowCount":1000,"columnCount":26}}}
              for i,(tab,_,_) in enumerate(c.SPECS)]
        session=Mock();session.get.return_value.ok=True
        session.get.return_value.json.return_value={"spreadsheetId":parity.SHEET,"sheets":rows}
        self.assertEqual(len(c.catalog(session)),5)
        rows[2]["properties"]["gridProperties"]["rowCount"]=10001
        with self.assertRaisesRegex(c.CreationAuditError,"GRID_BOUND"):c.catalog(session)


if __name__=="__main__":unittest.main()
