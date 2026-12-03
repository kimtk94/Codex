"""Offline dynamic issuer-review gate tests; no source/network requests."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from collections import Counter

from daily20 import load_spec
from issuer_ca_primary_evidence import run as primary_run
from issuer_ca_primary_workflow_gate import (
    HERE, REFERENCE_COMPLETE, REFERENCE_PARTIAL, REFERENCE_UNAVAILABLE, REPAIR_DIAGNOSTIC, read_rows, validate,
)


class PrimaryGateTests(unittest.TestCase):
    def fixture(self, *, coverage=25, complete=False, cases=True):
        spec = load_spec(HERE / "universe.json")
        manifest = json.loads((HERE / "issuer_ca_primary_sources.json").read_text(encoding="utf-8"))
        reference = REFERENCE_COMPLETE if complete else REFERENCE_PARTIAL
        flags = dict(research_only=True, production_writes=False, strategy_promoted=False)
        names = sorted(set(spec["core"] + spec["context"]) - {"^VIX"})
        compare = dict(version="daily20-corporate-action-crosscheck-v1",
                       status="CORPORATE_ACTION_CROSSCHECK_RESEARCH_HOLD",
                       session="2026-12-02", required=25, reference_status=reference,
                       reference_complete_for_numeric_diagnostic=complete,
                       independent_factor_certification=0, finality_verified=0,
                       yahoo_factor_sources_observed=coverage, candidate_numeric_agreement_events=0,
                       symbols=[dict(symbol=s, status=("PARTIAL_REFERENCE_RESEARCH_HOLD" if i < coverage else
                               "YAHOO_FACTOR_EVIDENCE_UNAVAILABLE_HOLD"), factor_independently_certified=False)
                                for i, s in enumerate(names)], **flags)
        queue = []
        if cases:
            for symbol, day, reason in (("QQQ","2018-06-18","CROSS_PROVIDER_EVIDENCE_INCOMPLETE_HOLD"),
                                        ("NVDA","2026-12-02","ALPACA_PROCESS_DATE_CUTOFF_POSSIBLE"),
                                        ("HYG","2020-12-01",REPAIR_DIAGNOSTIC)):
                queue.append(dict(symbol=symbol, ex_date=day, kind="DIVIDEND",
                    comparison_status="ALPACA_ONLY_EVENT_HOLD" if reason==REPAIR_DIAGNOSTIC else "YAHOO_ONLY_EVENT_HOLD",
                    diagnostic_reason=reason, source_status=reference,
                    resolved_by_issuer_evidence="False", independent_price_factor_certified="False",
                    vendor_policy_effect_observed=str(reason==REPAIR_DIAGNOSTIC), yahoo_repaired_event="0.01", alpaca_rate=""))
        comparisons = [dict(symbol=r["symbol"],ex_date=r["ex_date"],kind=r["kind"],
                            status=r["comparison_status"],candidate_not_certified="True") for r in queue]
        forensic = dict(version="daily20-corporate-action-forensics-v1",
                       status="CORPORATE_ACTION_EXCEPTION_FORENSICS_HOLD", session="2026-12-02",
                       reference_status=reference, required_symbols=25, independent_factor_certification=0,
                       finality_verified=0, issuer_identity_certified=0, issue_resolutions_issuer_verified=0,
                       identity_source_report_complete=True, review_exception_count=len(queue),
                       review_reason_counts=dict(Counter(r["diagnostic_reason"] for r in queue)),
                       exception_comparison_status_counts=dict(Counter(r["comparison_status"] for r in queue)),
                       yahoo_repair_suppression_observed=sum(r["diagnostic_reason"]==REPAIR_DIAGNOSTIC for r in queue),
                       **flags)
        with tempfile.TemporaryDirectory() as td:
            report=primary_run(manifest,queue,td,offline=True)
            unresolved=read_rows(Path(td)/"unresolved_review.csv")
        return dict(comparison=compare,comparisons=comparisons,forensic=forensic,queue=queue,
                    report=report,cases=unresolved,manifest=manifest,spec=spec)

    def test_zero_source_coverage_not_zero_exceptions_claim(self):
        r=validate(**self.fixture(coverage=0,cases=False))
        self.assertEqual(r["evidence_state"],"INCOMPLETE_HOLD")
        self.assertTrue(r["unreviewed_source_scope_unknown"])
        self.assertFalse(r["no_exception_claim_authorized"])
        self.assertEqual(r["scientific_approval"],"HOLD")

    def test_new_uncurated_case_and_repair_suppression(self):
        r=validate(**self.fixture())
        self.assertEqual(r["review_cases_observed"],3)
        self.assertEqual(r["unresolved_cases_observed"],2)
        self.assertEqual(r["repair_suppression_cases"],1)
        self.assertEqual(r["new_unmatched_review_keys"],["NVDA|2026-12-02"])

    def test_complete_numeric_scope_still_not_certified(self):
        r=validate(**self.fixture(complete=True,cases=False))
        self.assertEqual(r["evidence_state"],"OBSERVED_UNCERTIFIED_HOLD")
        self.assertEqual(r["source_finality_verified"],0)
        self.assertFalse(r["strategy_promoted"])

    def test_lost_unresolved_row_cannot_pass(self):
        d=self.fixture();d["cases"].pop()
        with self.assertRaisesRegex(ValueError,"UNRESOLVED_NOT_EXHAUSTIVE"):
            validate(**d)

    def test_lost_queue_row_cannot_pass(self):
        d=self.fixture();d["queue"].pop()
        with self.assertRaisesRegex(ValueError,"QUEUE_NOT_EXHAUSTIVE"):
            validate(**d)

    def test_governance_rejects_promotions_and_boolean_counts(self):
        for key,value in (("strategy_promoted",True),("factor_certified",1),("source_finality_verified",False)):
            d=self.fixture();d["report"][key]=value
            with self.assertRaises(ValueError):validate(**d)

    def test_wrong_issuer_claim_or_certified_row_rejected(self):
        for key,value in (("primary_claim_type","ISSUER_SPLIT_CONTEXT_ONLY"),("actual_payment_certified","True")):
            d=self.fixture();d["cases"][0][key]=value
            with self.assertRaisesRegex(ValueError,"ISSUER_ROW_MISMATCH"):validate(**d)

    def test_reference_count_and_duplicate_fail_closed(self):
        d=self.fixture(coverage=0,cases=False);d["comparison"]["yahoo_factor_sources_observed"]=25
        with self.assertRaisesRegex(ValueError,"COUNT_YAHOO_FACTOR_SOURCES_OBSERVED"):validate(**d)
        d=self.fixture();d["comparisons"].append(copy.deepcopy(d["comparisons"][0]))
        with self.assertRaisesRegex(ValueError,"DUPLICATE_ROW"):validate(**d)

    def test_source_manifest_and_row_counts_not_hardcoded(self):
        d=self.fixture();d["report"]["official_leads_applicable"]=15
        with self.assertRaisesRegex(ValueError,"COUNT_OFFICIAL_LEADS_APPLICABLE"):validate(**d)
        d=self.fixture();d["report"]["source_results"].pop(next(iter(d["report"]["source_results"])))
        with self.assertRaisesRegex(ValueError,"SOURCE_SET"):validate(**d)


    def test_malformed_empty_header_and_unknown_symbol_status(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"empty.csv";p.write_text("not_a_symbol\n",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"CSV_HEADER"):
                read_rows(p,("symbol","ex_date"))
        d=self.fixture(coverage=0,cases=False)
        d["comparison"]["symbols"][0]["status"]="UNRECOGNIZED"
        with self.assertRaisesRegex(ValueError,"SYMBOL_STATUS"):
            validate(**d)


    def unavailable_fixture(self, status):
        d=self.fixture()
        d["comparison"]["reference_status"]=status
        d["forensic"]["reference_status"]=status
        for r in d["comparison"]["symbols"]:
            r["status"]="NO_ALPACA_REFERENCE_HOLD"
        for row in d["comparisons"]:
            row["status"]="SOURCE_UNAVAILABLE_HOLD"
        for row in d["queue"]:
            row.update(comparison_status="SOURCE_UNAVAILABLE_HOLD", source_status=status,
                       diagnostic_reason="CROSS_PROVIDER_EVIDENCE_INCOMPLETE_HOLD",
                       vendor_policy_effect_observed="False")
        d["forensic"].update(review_reason_counts={"CROSS_PROVIDER_EVIDENCE_INCOMPLETE_HOLD":3},
            exception_comparison_status_counts={"SOURCE_UNAVAILABLE_HOLD":3},
            yahoo_repair_suppression_observed=0)
        with tempfile.TemporaryDirectory() as td:
            d["report"]=primary_run(d["manifest"],d["queue"],td,offline=True)
            d["cases"]=read_rows(Path(td)/"unresolved_review.csv")
        return d

    def test_known_unavailable_references_keep_all_rows_on_hold(self):
        for status in sorted(REFERENCE_UNAVAILABLE):
            with self.subTest(status=status):
                r=validate(**self.unavailable_fixture(status))
                self.assertEqual(r["evidence_state"],"INCOMPLETE_HOLD")
                self.assertEqual(r["unresolved_cases_observed"],3)
                self.assertTrue(r["unreviewed_source_scope_unknown"])
                self.assertEqual(r["source_finality_verified"],0)

    def test_unavailable_reference_cannot_report_numeric_matches(self):
        d=self.unavailable_fixture("CREDENTIALS_ISOLATED_PR_HOLD")
        d["comparisons"][0]["status"]="CROSS_PROVIDER_NUMERIC_MATCH_RESEARCH_ONLY"
        d["comparison"]["candidate_numeric_agreement_events"]=1
        with self.assertRaisesRegex(ValueError,"UNAVAILABLE_REFERENCE_CONTRADICTION"):
            validate(**d)

    def test_unknown_reference_status_still_rejected(self):
        d=self.unavailable_fixture("UNRECOGNIZED_SOURCE_HOLD")
        with self.assertRaisesRegex(ValueError,"REFERENCE_STATUS"):
            validate(**d)


if __name__ == "__main__":
    unittest.main()
