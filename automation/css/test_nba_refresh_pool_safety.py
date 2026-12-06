import re
import unittest
from datetime import date,datetime,timezone,timedelta
from unittest.mock import patch
import nba_refresh_pool as target


def sources():
    stamp=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    personal=[["Lead ID","Created Date","Email","My Mail Status","Description Class",
               "Description","Lead Status","Opportunity ID","Latest QQ Outbound Checked"]]
    recent=["2026-10-25","PRESENT","RNA-seq quote"]
    latest=[["SFDC Lead ID"]]
    for i in range(450):
        state="NO_PERSONAL_OUTBOUND_EVIDENCE" if i==1 else "SENT_AFTER_LEAD_CONFIRMED"
        personal.append([f"Lead-{i}","2026-10-25",f"lead{i}@example.com",state,
                        "PRESENT","RNA-seq quote","New","",stamp])
        latest.append([f"Lead-{i}"])
    return {
        "BI Followup Unified":[["Priority","Source","Record ID","Original Status"],
                               ["P0","CSS","ACT-1","미검토"]],
        "Lead My Sent Audit":personal,
        "SFDC Email Leads Raw":latest,
        "BI Unanswered Triage":[["Thread UID","Aging Days","Effective Queue"],
                                ["inbox:1","3","REVIEW_2D"]],
        "NBA Decision Checkboxes":[["Source","Record ID","완료 체크"]],
        "Lead Decision Ledger":[["Lead ID","Decision"]],
        "NBA Action Pool":[target.FIELDS[3:12]],
        "Automation Health":[["Source","Updated","State","Details"],
                             ["Lead My Sent Audit","2026-10-29 22:59 KST","PASS_VERIFIED",
                              "leads=450 after=449 prior_only=0 never=1"]],
    }


class FakeValues:
    def __init__(self, data):
        self.sources=data
        self.writes=[]
        self.read_ranges=[]
    def get(self, spreadsheetId,range,valueRenderOption):
        class Request:
            def __init__(self,value):self.value=value
            def execute(self):return {"values":self.value}
        self.read_ranges.append(range)
        name=range.split("'!")[0][1:]
        match=re.search(r"(\d+)$", range)
        if not match:
            raise AssertionError("Missing synthetic bounded range")
        return Request(self.sources[name][:int(match.group(1))])
    def batchUpdate(self,**kwargs):
        self.writes.append(("batchUpdate",kwargs))
        raise AssertionError("No writing expected")


class FakeAPI:
    def __init__(self,values,capacity=2000):
        self.reader=values
        self.capacity=capacity
    def values(self):return self.reader
    def get(self,**kwargs):
        class Request:
            def __init__(self,capacity,data):
                self.capacity=capacity
                self.data=data
            def execute(self):
                return {"sheets":[{"properties":{"title":tab,
                    "gridProperties":{"rowCount":len(rows)}}}
                    for tab,rows in self.data.items() if tab!="NBA Action Pool"] +
                    [{"properties":{"title":"NBA Action Pool",
                     "gridProperties":{"rowCount":self.capacity}}}]}
        return Request(self.capacity,self.reader.sources)


class LeadOnlyPreservationTests(unittest.TestCase):
    def row(self,rank,source,key,score=85,status="NO_PERSONAL_OUTBOUND_EVIDENCE",priority="P0"):
        return [rank,priority,score,source,key,"","","","","","",status,"","2026-12-06"]

    def fixture(self):
        old=[target.FIELDS,self.row(1,"CSS","private-css",90),self.row(2,"LEAD","private-old",76,priority="P1"),
             self.row(3,"QQ_MAIL","private-mail",50,priority="P2")]
        expected=[self.row(1,"LEAD","private-old",85),self.row(2,"LEAD","private-new-a"),
                  self.row(3,"LEAD","private-new-b")]
        return expected,old

    def test_missing_only_preserves_other_fields_and_reports_rank_and_score_drift(self):
        import copy
        expected,old=self.fixture()
        before=copy.deepcopy((expected,old))
        out=target.lead_only_preservation_preview(expected,old,set(),10)
        self.assertTrue(out["membership_only_candidate"])
        self.assertFalse(out["full_refresh_equivalent"])
        self.assertEqual((out["projected_rows"],out["nonlead_preserved"]),(5,2))
        self.assertEqual((out["existing_rank_changes"],out["nonlead_rank_changes"]),(2,1))
        self.assertEqual((out["score_refresh_candidates"],out["priority_refresh_candidates"]),(1,1))
        self.assertEqual(out["missing_priority_counts"],{"P0":2,"P1":0,"P2":0})
        self.assertEqual((expected,old),before)
        self.assertFalse(out["writer_authorized"])
        self.assertNotIn("private-",str(out))

    def test_missing_only_holds_extra_or_mail_state_drift(self):
        expected,old=self.fixture()
        old[2][11]="SENT_BEFORE_LEAD_ONLY"
        self.assertFalse(target.lead_only_preservation_preview(expected,old,set(),10)["membership_only_candidate"])
        expected,old=self.fixture()
        expected.pop(0)
        self.assertFalse(target.lead_only_preservation_preview(expected,old,set(),10)["membership_only_candidate"])

    def test_decision_padding_is_not_a_record_but_checked_or_partial_orphan_holds(self):
        row=lambda s,k,v:{"Source":s,"Record ID":k,"완료 체크":v}
        blocked,out=target.preview_decision_keys([row("","","FALSE"),row("","",""),
                  row("LEAD","private-1","TRUE"),row("CSS","private-2","FALSE")],[])
        self.assertEqual(blocked,{("LEAD","PRIVATE-1")})
        self.assertEqual(out,{"populated_checkbox_keys":2,"unbound_false_padding":2})
        for bad in (row("","","TRUE"),row("LEAD","","FALSE"),row("","private","FALSE"),
                    row("LEAD","private","MAYBE")):
            with self.assertRaisesRegex(ValueError,"NBA_PRESERVATION_DECISION"):
                target.preview_decision_keys([bad],[])

    def test_formula_pattern_covers_new_rows_and_refuses_stale_bound(self):
        matrix=[["완료 체크","출처별 남은 순번"]]
        for r in range(2,5):
            matrix.append([f'=IF(E{r}="","",COUNTIFS(\'NBA Decision Checkboxes\'!$A$2:$A$6544,D{r},\'NBA Decision Checkboxes\'!$B$2:$B$6544,E{r},\'NBA Decision Checkboxes\'!$C$2:$C$6544,TRUE)>0)',
                           f'=IF(E{r}="","",IF(O{r},9999,COUNTIFS($D$2:D{r},D{r},$O$2:O{r},FALSE)))'])
        out=target.preview_pool_formulas(matrix,3,3573)
        self.assertTrue(out["row_relative_pattern_verified"])
        self.assertFalse(out["formula_engine_verified"])
        with self.assertRaisesRegex(ValueError,"FORMULA_PATTERN"):
            target.preview_pool_formulas(matrix,3,7000)
        with self.assertRaisesRegex(ValueError,"FORMULA_RANGE"):
            target.preview_pool_formulas(matrix,4,3573)
        matrix[-1][1]="=FALSE"
        with self.assertRaisesRegex(ValueError,"FORMULA_PATTERN"):
            target.preview_pool_formulas(matrix,3,3573)

    def test_missing_only_refuses_blocked_duplicate_invalid_rank_or_capacity(self):
        for mode in ("blocked","duplicate","rank","capacity"):
            with self.subTest(mode=mode):
                expected,old=self.fixture();blocked=set();capacity=10
                if mode=="blocked":blocked.add(("CSS","PRIVATE-CSS"))
                if mode=="duplicate":old.append(old[1][:])
                if mode=="rank":old[2][0]=8
                if mode=="capacity":capacity=5
                with self.assertRaisesRegex(ValueError,"NBA_PRESERVATION"):
                    target.lead_only_preservation_preview(expected,old,blocked,capacity)


class LiveDryRunTests(unittest.TestCase):
    def test_kst_business_day_rollover_and_naive_clock_rejected(self):
        before = datetime(2026, 10, 28, 14, 59, 59, tzinfo=timezone.utc)
        after = before + timedelta(seconds=1)
        self.assertEqual(target.kst_business_date(before), date(2026, 10, 28))
        self.assertEqual(target.kst_business_date(after), date(2026, 10, 29))
        with self.assertRaisesRegex(ValueError, "NBA_BUSINESS_CLOCK_UNVERIFIED"):
            target.kst_business_date(datetime(2026, 10, 29))

    def test_365_day_boundary_agrees_with_kst_preview_without_writes(self):
        vals = sources()
        # Exactly 365 days old before KST midnight, 366 days old afterward.
        vals["Lead My Sent Audit"][2][1] = "2025-10-28"
        before = datetime(2026, 10, 28, 14, 59, 59, tzinfo=timezone.utc)
        for clock, expected in ((before, 3), (before + timedelta(seconds=1), 2)):
            with self.subTest(clock=clock):
                v = FakeValues(vals)
                with patch.object(target, "kst_business_date",
                                  return_value=target.kst_business_date(clock)):
                    self.assertEqual(target.sync(FakeAPI(v), dry_run=True), expected)
                self.assertEqual(v.writes, [])

    def test_read_all_sources_without_mutation(self):
        v=FakeValues(sources())
        api=FakeAPI(v)
        with patch.object(target,"kst_business_date") as mockdate:
            mockdate.return_value=date(2026,10,29)
            self.assertEqual(target.sync(api,dry_run=True),3)
        self.assertEqual(v.writes,[])

    def test_dry_run_reports_missing_lead_without_writing(self):
        vals=sources()
        v=FakeValues(vals)
        with patch.object(target,"kst_business_date") as mockdate, patch("builtins.print") as log:
            mockdate.return_value=date(2026,10,29)
            self.assertEqual(target.sync(FakeAPI(v),dry_run=True),3)
        lines=[str(c.args[0]) for c in log.call_args_list if c.args]
        line=next(x for x in lines if x.startswith("NBA_LEAD_POOL_DRIFT="))
        import json
        data=json.loads(line.split("=",1)[1])
        self.assertEqual(data["missing"],1)
        self.assertEqual(data["state"],"DRIFT_REVIEW")
        self.assertNotIn("Lead-1",line)
        self.assertEqual(v.writes,[])

    def test_pool_drift_distinguishes_status_duplicate_and_extra(self):
        expected=[["","","","LEAD","private-a","","","","","","",
                   "NO_PERSONAL_OUTBOUND_EVIDENCE"]]
        def row(key,status):
            return ["LEAD",key,"","","","","","",status]
        observed=[target.FIELDS[3:12],
                  row("private-a","SENT_BEFORE_LEAD_ONLY"),
                  row("private-a","SENT_BEFORE_LEAD_ONLY"),
                  row("private-b","NO_PERSONAL_OUTBOUND_EVIDENCE")]
        data=target.lead_pool_drift(expected,observed)
        self.assertEqual((data["missing"],data["extra"],data["mail_status_mismatch"],
                          data["observed_duplicates"]),(0,1,1,1))
        self.assertNotIn("private-",str(data))
        self.assertEqual(target.lead_pool_drift(expected,[]),
                         {"state":"POOL_SCHEMA_UNVERIFIED"})

    def test_pool_drift_partitions_missing_and_extra_without_identifiers(self):
        first="NO_PERSONAL_OUTBOUND_EVIDENCE"
        prior="SENT_BEFORE_LEAD_ONLY"
        def candidate(key,status):
            return ["","","","LEAD",key,"","","","","","",status]
        def existing(key,status):
            return ["LEAD",key,"","","","","","",status]
        expected=[candidate("private-a",first),candidate("private-b",prior),
                  candidate("private-c",prior)]
        observed=[target.FIELDS[3:12],existing("private-c",prior),
                  existing("private-d",first)]
        data=target.lead_pool_drift(expected,observed)
        self.assertEqual(data["missing_by_mail_status"],{first:1,prior:1})
        self.assertEqual(data["extra_by_mail_status"],{first:1,prior:0})
        self.assertEqual(sum(data["missing_by_mail_status"].values()),data["missing"])
        self.assertEqual(sum(data["extra_by_mail_status"].values()),data["extra"])
        self.assertNotIn("private-",str(data))
        self.assertEqual(data["state"],"DRIFT_REVIEW")

    def test_overflow_refuses_write(self):
        v=FakeValues(sources())
        with self.assertRaisesRegex(ValueError,"exceeds pool capacity"):
            target.sync(FakeAPI(v,capacity=1),dry_run=False)
        self.assertEqual(v.writes,[])

    def test_prior_completed_id_is_suppressed(self):
        vals=sources()
        vals["NBA Decision Checkboxes"].append(["LEAD","Lead-1",True])
        v=FakeValues(vals)
        self.assertEqual(target.sync(FakeAPI(v),dry_run=True),2)
        self.assertEqual(v.writes,[])

    def test_stale_personal_sheet_blocks_write(self):
        vals=sources()
        vals["Automation Health"][1][2]="MANUAL_VERIFIED"
        v=FakeValues(vals)
        with self.assertRaisesRegex(ValueError,"not verified"):
            target.sync(FakeAPI(v),dry_run=False)
        self.assertEqual(v.writes,[])

    def test_more_than_one_thousand_leads_are_all_read_without_truncation(self):
        vals=sources()
        stamp=vals["Lead My Sent Audit"][1][-1]
        for i in range(450,1053):
            vals["Lead My Sent Audit"].append(
                [f"Lead-{i}","2026-11-20",f"lead{i}@example.com",
                 "SENT_AFTER_LEAD_CONFIRMED","PRESENT","RNA","New","",stamp])
            vals["SFDC Email Leads Raw"].append([f"Lead-{i}"])
        v=FakeValues(vals)
        with patch.object(target,"kst_business_date") as mockdate:
            mockdate.return_value=date(2026,11,23)
            self.assertEqual(target.sync(FakeAPI(v),dry_run=True),3)
        self.assertIn("'Lead My Sent Audit'!A1:T1054",v.read_ranges)
        self.assertIn("'SFDC Email Leads Raw'!A1:W1054",v.read_ranges)
        self.assertEqual(v.writes,[])

    def test_unverified_grid_cannot_silently_truncate_lead_source(self):
        with self.assertRaisesRegex(ValueError,"NBA_SOURCE_TAB_MISSING_OR_AMBIGUOUS"):
            target.source_rows({"sheets":[]},"Lead My Sent Audit")
        huge={"sheets":[{"properties":{"title":"Lead My Sent Audit",
            "gridProperties":{"rowCount":10001}}}]}
        with self.assertRaisesRegex(ValueError,"NBA_SOURCE_GRID_SIZE_UNVERIFIED"):
            target.source_rows(huge,"Lead My Sent Audit")

    def test_report_mismatch_blocks_write(self):
        vals=sources()
        vals["SFDC Email Leads Raw"].pop()
        v=FakeValues(vals)
        with self.assertRaisesRegex(ValueError,"do not match"):
            target.sync(FakeAPI(v),dry_run=False)
        self.assertEqual(v.writes,[])


    def test_full_lead_parity_reports_counts_not_identifiers(self):
        parity=target.full_lead_id_parity(
            [{"Lead ID":"synthetic-private-a"}, {"Lead ID":"synthetic-private-b"}],
            [{"SFDC Lead ID":"synthetic-private-a"}, {"SFDC Lead ID":"synthetic-private-c"}])
        self.assertEqual((parity["source_ids"], parity["audit_ids"]), (2,2))
        self.assertEqual((parity["source_only"], parity["audit_only"]), (1,1))
        self.assertFalse(parity["valid"])
        self.assertNotIn("synthetic-private", str(parity))

    def test_duplicate_ids_block_even_when_sets_equal(self):
        for tab in ("Lead My Sent Audit", "SFDC Email Leads Raw"):
            with self.subTest(tab=tab):
                vals=sources()
                duplicate=list(vals[tab][1])
                duplicate[0]=duplicate[0].lower()
                vals[tab].append(duplicate)
                v=FakeValues(vals)
                with self.assertRaisesRegex(ValueError,"row integrity failure"):
                    target.sync(FakeAPI(v),dry_run=False)
                self.assertEqual(v.writes,[])

    def test_populated_row_missing_id_blocks_write(self):
        vals=sources()
        vals["Lead My Sent Audit"].append(["", "2026-10-25"])
        v=FakeValues(vals)
        with self.assertRaisesRegex(ValueError,"row integrity failure"):
            target.sync(FakeAPI(v),dry_run=False)
        self.assertEqual(v.writes,[])

    def test_blank_padding_not_a_record(self):
        p=target.full_lead_id_parity(
            [{"Lead ID":"X"}, {"Lead ID":"", "Other":""}],
            [{"SFDC Lead ID":"x"}])
        self.assertTrue(p["valid"])
        self.assertEqual(p["audit_rows"],1)


    def test_transient_get_503_retries_then_succeeds(self):
        from googleapiclient.errors import HttpError
        from httplib2 import Response
        from unittest.mock import Mock
        req=Mock()
        req.execute.side_effect=[HttpError(Response({"status":"503"}), b"{}"),
                                 {"values":[["ID"],["X"]]}]
        api=Mock()
        api.values.return_value.get.return_value=req
        with patch.object(target.time,"sleep") as sleep:
            self.assertEqual(target.fetch(api,"fake","fake","A2"), [{"ID":"X"}])
        self.assertEqual(req.execute.call_count,2)
        sleep.assert_called_once_with(1)

    def test_permanent_503_and_403_fail_closed_with_bounded_attempts(self):
        from googleapiclient.errors import HttpError
        from httplib2 import Response
        from unittest.mock import Mock
        for status, attempts in ((502,3),(503,3),(403,1)):
            with self.subTest(status=status):
                req=Mock()
                req.execute.side_effect=HttpError(Response({"status":str(status)}),b"{}")
                api=Mock()
                api.values.return_value.get.return_value=req
                with patch.object(target.time,"sleep"):
                    with self.assertRaisesRegex(RuntimeError,f"status={status} attempts={attempts}"):
                        target.fetch(api,"fake","fake","A2")
                self.assertEqual(req.execute.call_count,attempts)

    def test_lead_parity_logged_before_unrelated_mail_read_failure(self):
        from contextlib import redirect_stdout
        from io import StringIO
        v=FakeValues(sources())
        real_fetch=target.fetch
        def broken(api, book, tab, bound):
            if tab=="BI Unanswered Triage":
                raise RuntimeError("synthetic unavailable")
            return real_fetch(api,book,tab,bound)
        out=StringIO()
        with patch.object(target,"fetch",side_effect=broken), redirect_stdout(out):
            with self.assertRaisesRegex(RuntimeError,"synthetic unavailable"):
                target.sync(FakeAPI(v),dry_run=False)
        self.assertIn("NBA_FULL_LEAD_ID_PARITY=",out.getvalue())
        self.assertIn('"valid": true',out.getvalue())
        self.assertEqual(v.writes,[])


if __name__=="__main__":
    unittest.main()
