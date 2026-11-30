"""Shadow admission audit: no mutation, no settlement synthesis, no live writes."""
import argparse
from collections import Counter
import gzip
import io
import json
from pathlib import Path
from issuer_archive_fallback import audit as prove, open_verified, read_member, digest, require, OLD, FAILED, REPORT, LIMIT

SETTLEMENT = "research/forward_settlement_integrity/report.json"
GAP = "research/issuer_ca_gap_audit.json"
FINALITY = "research/source_finality/report.json"
SOURCES = {"bull_journal_sha256":"research/forward_shadow/journal.jsonl",
           "bear_journal_sha256":"research/bear_forward/journal.jsonl", "qc_sha256":"qc.json"}
QLD_SHA = "223970087d3561ba6aa29b434066cb6bc8c8d985bb082b12ae4bec9639ad934a"

def settlement_inventory(report, actual_hashes, session):
    require(report["research_only"] is True and report["production_writes"] is False
            and report["strategy_promoted"] is False and report["live_execution"] is False
            and report["actual_forward_outcomes_approved_for_attribution"] is False,
            "settlement governance HOLD")
    require(report["source_digests"] == actual_hashes and report["original_journals_unchanged"] is True,
            "settlement lineage HOLD")
    rows = report["observations"]
    require(len(rows) == report["signal_count"] == report["pending_unmatured"] == 240
            and report["settled_events"] == 0, "settlement inventory HOLD")
    require(len({x["original_signal_hash"] for x in rows}) == len(rows)
            and all(x["state"] == "PENDING_UNMATURED_4_XNYS_SESSIONS"
                    and x["original_settlement_hash"] is None for x in rows), "settlement state HOLD")
    counts = Counter(x["exit_date"] for x in rows)
    return dict(signal_count=len(rows), historical_pending=len(rows), maturity_date_counts=dict(sorted(counts.items())),
                due_by_failed_session=sum(n for day,n in counts.items() if day <= session),
                settled_by_this_audit=0, current_settlement_state="UNVERIFIED")

def run(old_path, failed_path):
    proof = prove(old_path, failed_path)
    with open_verified(old_path, OLD[2]) as old, open_verified(failed_path, FAILED[2]) as failed:
        gap = json.loads(read_member(failed, GAP))
        finality = json.loads(read_member(failed, FINALITY))
        primary = json.loads(read_member(failed, REPORT))
        require(gap["both_archived_sources_verified"] is False and gap["issuer_payments_certified"] == 0
                and gap["source_finality_verified"] == 0 and gap["research_only"] is True
                and gap["production_writes"] is False and gap["strategy_promoted"] is False,
                "original gap boundary HOLD")
        events = {(x["symbol"],x["ex_date"]):x for x in gap["events"]}
        require(len(gap["events"]) == 2 and set(events) == {("QQQ","2018-06-18"),("QLD","2023-09-20")}
                and all(x["research_hold"] is True and all(x[k] is False for k in
                    ("actual_payment_certified","independent_adjustment_factor_certified","independent_close_certified",
                     "issuer_ex_date_and_amount_jointly_certified")) for x in events.values()), "event boundary HOLD")
        qqq = events[("QQQ","2018-06-18")]
        qld = events[("QLD","2023-09-20")]
        require(qqq["archived_evidence_status"] == "SOURCE_NOT_FETCHED_HOLD" and qqq["source_body_sha256"] is None,
                "QQQ original failure HOLD")
        s = primary["source_results"]["QLD_2025_FORM_8937_SPLIT"]
        require(s["source_id"] == "QLD_2025_FORM_8937_SPLIT"
                and s["url"] == "https://www.proshares.com/globalassets/proshares/form-8937/qld-form-8937.pdf"
                and s["source_kind"] == "issuer_fund_report_pdf" and s["status"] == "FETCHED_SOURCE_UNCERTIFIED"
                and s["source_claim_independently_certified"] is False
                and s["anchor_grade_by_claim"]["QLD|2023-09-20"] == "BOTH_NEARBY_ANCHORS_OBSERVED"
                and s["raw_archive"] == "raw/qld_2025_form_8937_split.pdf.gz"
                and qld["archived_evidence_status"] == "SOURCE_BYTES_AND_ANCHORS_VERIFIED_PAYMENT_UNCERTIFIED",
                "QLD evidence identity HOLD")
        with gzip.GzipFile(fileobj=io.BytesIO(read_member(failed,"research/issuer_ca_primary/"+s["raw_archive"]))) as g:
            raw = g.read(LIMIT+1)
        require(raw.startswith(b"%PDF") and len(raw) == s["body_bytes"] == 144122
                and digest(raw) == s["body_sha256"] == qld["source_body_sha256"] == QLD_SHA, "QLD bytes HOLD")
        require(finality["session"] == "2026-11-27" and finality["verified"] == 0
                and finality["required"] == 26 and finality["research_hold"] is True
                and finality["external_regular_close_independent_certified"] is False,
                "close finality HOLD")
        require(SETTLEMENT not in failed.namelist(), "unexpected failed-run settlement HOLD")
        source_hashes = {k:digest(read_member(old,v)) for k,v in SOURCES.items()}
        settlement = settlement_inventory(json.loads(read_member(old,SETTLEMENT)),source_hashes,finality["session"])
        protected = {n:digest(read_member(old,n)) for n in old.namelist()
                     if n.startswith(("research/forward_shadow/","research/bear_forward/",
                                      "research/forward_settlement_integrity/","research/stability/snapshots/"))}
    require(digest(Path(old_path).read_bytes()) == OLD[2] and digest(Path(failed_path).read_bytes()) == FAILED[2],
            "input mutation HOLD")
    return dict(status="SHADOW_ARCHIVE_ADMISSION_ONLY", research_only=True, production_writes=False,
                operational_recovery=False, strategy_promoted=False, live_execution=False,
                original_both_archived_sources_verified=False, proposed_historical_evidence_available=True,
                qqq_live_failure=proof["live_failure"], qqq_historical_sha256=proof["body_sha256"],
                qld_verified_bytes_sha256=QLD_SHA, issuer_payments_certified=0, source_finality_verified=0,
                settlement=settlement, protected_member_hashes=protected, source_archive_hashes_unchanged=True,
                note="Separate shadow report only. QLD anchor grade inherited from pinned prior report, not PDF re-extraction. Missing settlement report is not evidence of zero settlements elsewhere.")

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("old")
    p.add_argument("failed")
    a=p.parse_args()
    print(json.dumps(run(a.old,a.failed),sort_keys=True,indent=2))
