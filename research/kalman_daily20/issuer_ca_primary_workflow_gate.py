#!/usr/bin/env python3
"""Reconcile today's observed issuer-review rows; incomplete evidence stays HOLD."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path

from corporate_action_forensics import EXPECTED_ISSUES, REPAIR_DIAGNOSTIC
from corporate_actions_compare import MATCH_STATUSES
from daily20 import load_spec
from issuer_ca_primary_evidence import (
    OUT_FIELDS, compare_issuer_claim, valid_day, validate_manifest,
)

HERE = Path(__file__).resolve().parent
VERSION = "daily20-issuer-ca-primary-workflow-gate-v1"
REFERENCE_COMPLETE = "ALPACA_ACTIONS_RETRIEVED_UNCERTIFIED"
REFERENCE_PARTIAL = "ALPACA_ACTIONS_INCOMPLETE_OR_UNKNOWN_HOLD"
# Enumerated terminal HOLD states emitted by corporate_actions_reference.collect.
REFERENCE_UNAVAILABLE = frozenset({
    "CREDENTIALS_ISOLATED_PR_HOLD", "CREDENTIALS_NOT_CONFIGURED_HOLD",
    "PAGINATION_LOOP_HOLD", "PAGE_LIMIT_REACHED_HOLD",
    "SOURCE_FETCH_OR_SCHEMA_HOLD",
})


def require(condition, code):
    if not condition:
        raise ValueError("PRIMARY_GATE_" + code)


def exact_count(report, field, expected):
    require(type(report.get(field)) is int and report[field] == expected,
            "COUNT_" + field.upper())


def governance(report, version, status, zero_fields):
    require(isinstance(report, dict) and report.get("version") == version
            and report.get("status") == status, "SCHEMA_OR_STATUS")
    require(report.get("research_only") is True
            and report.get("production_writes") is False
            and report.get("strategy_promoted") is False, "GOVERNANCE")
    for field in zero_fields:
        exact_count(report, field, 0)


def indexed(rows, fields, allowed):
    result = {}
    for row in rows:
        key = tuple(row.get(field) for field in fields)
        require(key[0] in allowed and valid_day(key[1]), "ROW_IDENTITY")
        if len(key) == 3:
            require(key[2] in ("DIVIDEND", "SPLIT"), "ROW_EVENT_KIND")
        require(key not in result, "DUPLICATE_ROW")
        result[key] = row
    return result


def csv_cell(value):
    return "" if value is None else str(value)


def validate(comparison, comparisons, forensic, queue, report, cases, manifest, spec):
    governance(comparison, "daily20-corporate-action-crosscheck-v1",
               "CORPORATE_ACTION_CROSSCHECK_RESEARCH_HOLD",
               ("independent_factor_certification", "finality_verified"))
    governance(forensic, "daily20-corporate-action-forensics-v1",
               "CORPORATE_ACTION_EXCEPTION_FORENSICS_HOLD",
               ("independent_factor_certification", "finality_verified",
                "issuer_identity_certified", "issue_resolutions_issuer_verified"))
    governance(report, "daily20-issuer-ca-primary-evidence-v1",
               "ISSUER_PRIMARY_SOURCE_EVIDENCE_RESEARCH_HOLD",
               ("source_finality_verified", "factor_certified",
                "issuer_action_payments_certified", "issuer_identities_certified"))
    require(valid_day(comparison.get("session"))
            and forensic.get("session") == comparison["session"], "SESSION")
    reference = comparison.get("reference_status")
    require(reference in {REFERENCE_COMPLETE, REFERENCE_PARTIAL} | REFERENCE_UNAVAILABLE
            and forensic.get("reference_status") == reference
            and comparison.get("reference_complete_for_numeric_diagnostic")
            is (reference == REFERENCE_COMPLETE), "REFERENCE_STATUS")
    exact_count(comparison, "required", 25)
    exact_count(forensic, "required_symbols", 25)
    require(forensic.get("identity_source_report_complete") is True, "IDENTITY_COVERAGE")
    allowed = set(spec["core"] + spec["context"]) - {"^VIX"}
    require(len(allowed) == 25, "UNIVERSE")
    symbols = comparison.get("symbols")
    require(isinstance(symbols, list) and len(symbols) == 25
            and {r["symbol"] for r in symbols} == allowed
            and all(r.get("factor_independently_certified") is False for r in symbols),
            "SYMBOL_COVERAGE")
    allowed_statuses = {"YAHOO_FACTOR_EVIDENCE_UNAVAILABLE_HOLD",
        "NO_ALPACA_REFERENCE_HOLD", "PARTIAL_REFERENCE_RESEARCH_HOLD",
        "EVENT_DIFFERENCES_OR_INCOMPLETE_HOLD", "ALL_OBSERVED_EVENTS_NUMERICALLY_MATCH_UNCERTIFIED"}
    require(all(r.get("status") in allowed_statuses for r in symbols), "SYMBOL_STATUS")
    observed = {r["symbol"] for r in symbols
                if r["status"] != "YAHOO_FACTOR_EVIDENCE_UNAVAILABLE_HOLD"}
    exact_count(comparison, "yahoo_factor_sources_observed", len(observed))
    pairs = indexed(comparisons, ("symbol", "ex_date", "kind"), allowed)
    require(all(key[0] in observed and row.get("candidate_not_certified") == "True"
                and row.get("status") in MATCH_STATUSES | EXPECTED_ISSUES
                for key, row in pairs.items()), "COMPARISON_ROW")
    matches = sum(row["status"] in MATCH_STATUSES for row in pairs.values())
    exact_count(comparison, "candidate_numeric_agreement_events", matches)
    # Offline/unavailable references cannot yield numeric comparison matches.
    # Preserve all Yahoo-side rows as unavailable, never evidence of absence.
    if reference in REFERENCE_UNAVAILABLE:
        require(all(r["status"] == "NO_ALPACA_REFERENCE_HOLD"
                    for r in symbols if r["symbol"] in observed)
                and all(row["status"] == "SOURCE_UNAVAILABLE_HOLD"
                        for row in pairs.values())
                and matches == 0, "UNAVAILABLE_REFERENCE_CONTRADICTION")
    issues = {key: row for key, row in pairs.items() if row["status"] not in MATCH_STATUSES}
    review = indexed(queue, ("symbol", "ex_date", "kind"), allowed)
    require(set(review) == set(issues), "QUEUE_NOT_EXHAUSTIVE")
    for key, row in review.items():
        require(row["comparison_status"] == issues[key]["status"]
                and row["source_status"] == reference
                and row["resolved_by_issuer_evidence"] == "False"
                and row["independent_price_factor_certified"] == "False"
                and row["vendor_policy_effect_observed"] ==
                    str(row["diagnostic_reason"] == REPAIR_DIAGNOSTIC), "QUEUE_ROW")
    exact_count(forensic, "review_exception_count", len(review))
    require(forensic.get("review_reason_counts") ==
            dict(Counter(row["diagnostic_reason"] for row in queue))
            and forensic.get("exception_comparison_status_counts") ==
            dict(Counter(row["comparison_status"] for row in queue)), "QUEUE_COUNTS")
    kept = [row for row in queue if row["diagnostic_reason"] != REPAIR_DIAGNOSTIC]
    exact_count(forensic, "yahoo_repair_suppression_observed", len(queue) - len(kept))
    # Preserve the producer's unique symbol/ex-date identity contract.
    indexed(queue, ("symbol", "ex_date"), allowed)
    pending = indexed(kept, ("symbol", "ex_date"), allowed)
    output = indexed(cases, ("symbol", "ex_date"), allowed)
    require(set(output) == set(pending), "UNRESOLVED_NOT_EXHAUSTIVE")
    sources, claims = validate_manifest(manifest)
    evidence = report.get("source_results")
    require(isinstance(evidence, dict) and set(evidence) == set(sources), "SOURCE_SET")
    for sid, value in evidence.items():
        source = sources[sid]
        require(value.get("source_id") == sid and value.get("url") == source["url"]
                and value.get("source_kind") == source["kind"]
                and value.get("source_claim_independently_certified") is False,
                "SOURCE_GOVERNANCE")
        grades = value.get("anchor_grade_by_claim")
        eligible = {"|".join(key) for key, claim in claims.items() if claim["source_id"] == sid}
        require(isinstance(grades, dict) and set(grades) <= eligible
                and set(grades.values()) <= {"BOTH_NEARBY_ANCHORS_OBSERVED",
                                            "ANCHORS_NOT_VERIFIED_HOLD"}, "SOURCE_ANCHORS")
        require(not grades or value.get("body_sha256") is not None, "ANCHORS_WITHOUT_BODY")
    for key, row in pending.items():
        claim = claims.get(key)
        extra = compare_issuer_claim(row, claim, evidence[claim["source_id"]] if claim else None)
        expected = {
            "symbol": row["symbol"], "ex_date": row["ex_date"],
            "comparison_status": row["comparison_status"],
            "prior_diagnostic_reason": row["diagnostic_reason"],
            "yahoo_repaired_event": row["yahoo_repaired_event"], "alpaca_rate": row["alpaca_rate"],
            **extra, "actual_payment_certified": False,
            "independent_adjustment_factor_certified": False, "independent_close_certified": False,
        }
        require(set(expected) == set(OUT_FIELDS)
                and all(output[key].get(k) == csv_cell(v) for k, v in expected.items()),
                "ISSUER_ROW_MISMATCH")
    counts = Counter(claims[key]["claim_type"] for key in pending if key in claims)
    grades = Counter(row["primary_evidence_grade"] for row in cases)
    for field, expected in {
        "source_count": len(sources), "curated_official_leads": len(claims),
        "review_cases_observed": len(queue), "unresolved_cases_analyzed": len(kept),
        "remaining_review_case_count": len(kept), "official_leads_applicable": sum(counts.values()),
        "issuer_fund_historical_document_leads": counts["ISSUER_FUND_HISTORICAL_USD"],
        "sec_filed_third_party_quote_leads": counts["SEC_FILED_THIRD_PARTY_ISSUER_AMOUNT_QUOTE"],
        "issuer_split_context_leads": counts["ISSUER_SPLIT_CONTEXT_ONLY"],
        "issuer_split_source_anchor_supported_cases":
            grades["ISSUER_2025_SPLIT_OBSERVED_2023_CASH_PAYMENT_HOLD"],
        "raw_source_fetch_success": sum(v.get("body_sha256") is not None for v in evidence.values()),
        "live_source_anchor_supported_cases": len(cases) - grades["NO_CURATED_PRIMARY_SOURCE_HOLD"]
            - grades["OFFICIAL_SOURCE_ANCHORS_NOT_LIVE_ATTESTED_HOLD"],
    }.items():
        exact_count(report, field, expected)
    require(report.get("status_counts") == dict(grades), "ISSUER_GRADE_COUNTS")
    for field in ("split_2025_is_not_cash_2023_attestation",
                  "sec_hosted_third_party_quote_not_issuer_certified",
                  "source_content_does_not_certify_price_adjustment"):
        require(report.get(field) is True, "CLAIM_BOUNDARY")
    complete = reference == REFERENCE_COMPLETE and observed == allowed
    return {
        "version": VERSION, "workflow_gate": "PASS", "session": comparison["session"],
        "evidence_state": "OBSERVED_UNCERTIFIED_HOLD" if complete else "INCOMPLETE_HOLD",
        "reference_status": reference, "yahoo_factor_sources_observed": len(observed),
        "required_factor_sources": 25, "review_cases_observed": len(queue),
        "repair_suppression_cases": len(queue) - len(kept), "unresolved_cases_observed": len(cases),
        "unreviewed_source_scope_unknown": not complete,
        "no_exception_claim_authorized": False, "curated_leads_applicable": sum(counts.values()),
        "uncovered_curated_leads": len(claims) - sum(counts.values()),
        "new_unmatched_review_keys": sorted("|".join(key) for key in pending if key not in claims),
        "downstream_research_may_continue": True, "scientific_approval": "HOLD",
        "source_finality_verified": 0, "factor_certified": 0,
        "issuer_action_payments_certified": 0, "research_only": True,
        "production_writes": False, "strategy_promoted": False, "live_execution": False,
    }


def read_rows(path, required_fields=()):
    with Path(path).open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        require(bool(reader.fieldnames) and len(reader.fieldnames) == len(set(reader.fieldnames))
                and set(required_fields) <= set(reader.fieldnames), "CSV_HEADER")
        rows = list(reader)
    require(all(None not in row and None not in row.values() for row in rows), "CSV_SHAPE")
    return rows


def run(comparison_dir, forensic_dir, primary_dir, manifest_path, spec_path):
    comparison_dir, forensic_dir, primary_dir = map(Path, (comparison_dir, forensic_dir, primary_dir))
    files = {
        "comparison": comparison_dir / "report.json",
        "comparisons": comparison_dir / "event_comparison.csv",
        "forensic": forensic_dir / "report.json", "queue": forensic_dir / "review_queue.csv",
        "report": primary_dir / "report.json", "cases": primary_dir / "unresolved_review.csv",
        "manifest": Path(manifest_path), "spec": Path(spec_path),
    }
    required = {
        "comparisons": ("symbol", "ex_date", "kind", "status", "candidate_not_certified"),
        "queue": ("symbol", "ex_date", "kind", "comparison_status", "diagnostic_reason",
                  "source_status", "resolved_by_issuer_evidence", "independent_price_factor_certified",
                  "vendor_policy_effect_observed", "yahoo_repaired_event", "alpaca_rate"),
        "cases": OUT_FIELDS,
    }
    data = {k: (read_rows(p, required[k]) if p.suffix == ".csv" else json.loads(p.read_text(encoding="utf-8")))
            for k, p in files.items()}
    data["spec"] = load_spec(files["spec"])
    result = validate(**data)
    result["input_sha256"] = {k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in files.items()}
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("comparison-dir", "forensic-dir", "primary-dir", "out"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--manifest", default=str(HERE / "issuer_ca_primary_sources.json"))
    p.add_argument("--spec", default=str(HERE / "universe.json"))
    a = p.parse_args()
    result = run(a.comparison_dir, a.forensic_dir, a.primary_dir, a.manifest, a.spec)
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("DAILY20_CA_PRIMARY_GATE", result["workflow_gate"], result["evidence_state"],
          "observed", result["review_cases_observed"], "unresolved", result["unresolved_cases_observed"],
          "factor sources", result["yahoo_factor_sources_observed"], "/25", "CERTIFIED 0/26 HOLD")


if __name__ == "__main__":
    main()
