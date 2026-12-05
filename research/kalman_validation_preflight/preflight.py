"""Audit pinned readiness evidence, never an admission or live execution service."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

HERE=Path(__file__).resolve().parent
FOLDERS=("failed-prior","failed-latest","ops","watchdog","history")
PENDING_FIELDS=("start_session","end_session","approved_protocol_sha256","independent_evaluator_sha256",
                "approved_source_vintage_manifest_sha256","approved_sample_and_multiplicity_plan","approved_journal_id")

def require(ok,code):
    if not ok: raise ValueError(code)

def governance(d):
    require(d.get("research_only") is True and d.get("production_writes") is False
            and d.get("strategy_promoted") is False,"GOVERNANCE")
    if "live_execution" in d: require(d["live_execution"] is False,"LIVE_FLAG")
    if "approved_live" in d: require(d["approved_live"] is False,"LIVE_FLAG")

def load_member(base,pattern,sha):
    root=base.resolve(strict=True)
    matches=list(base.glob(pattern))
    require(len(matches)==1,"MEMBER_COUNT")
    p=matches[0]
    require(p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(root),"MEMBER_PATH")
    b=p.read_bytes()
    require(hashlib.sha256(b).hexdigest()==sha,"MEMBER_HASH")
    d=json.loads(b)
    require(isinstance(d,dict),"MEMBER_SCHEMA")
    return d

def validate_proposal(p):
    require(p.get("schema")=="kalman-independent-validation-proposal-v1" and p.get("status")=="DRAFT_NOT_ACTIVE","DRAFT_STATUS")
    require(p.get("research_only") is True and p.get("capture_authorized") is False
            and p.get("live_execution") is False and p.get("production_writes") is False
            and p.get("existing_protocol_1078_unchanged") is True,"DRAFT_GOVERNANCE")
    require(all(k in p and p[k] is None for k in PENDING_FIELDS),"APPROVAL_NOT_IN_SCOPE")
    require(type(p.get("new_study_admitted_sessions")) is int and p["new_study_admitted_sessions"]==0,"NEW_STUDY_COUNT")
    require(p.get("universe")=="PRIMARY16" and p.get("symbols")==["SPY","QQQ","IWM","AAPL","MSFT","AMZN","GOOGL","META","NVDA","AMD","AVGO","MU","TSLA","PLTR","JPM","XOM"]
            and p.get("max_positions")==5 and p.get("no_leverage") is True,"PORTFOLIO_LOCK")
    require(p.get("entry")=="NEXT_XNYS_OPEN" and p.get("exit")=="FOURTH_XNYS_CLOSE"
            and p.get("candidate_spacing")=="ORIGINAL_STRICT_AFTER_PRIOR_RETAINED_CANDIDATE_EXIT"
            and p.get("bear_policy")=="ORIGINAL_BEAR_LOGISTIC_UNCHANGED","HORIZON_LOCK")
    require(p.get("primary")=="HALF_BULL" and p.get("secondary")=="COST_VOL_BULL_FIXED60"
            and p.get("incumbent")=="ORIGINAL" and p.get("bull_ev_label_cost_bp")==20
            and p.get("bull_primary_ticket_multiplier")==.5
            and p.get("bull_secondary_extra_admission_cost_bp")==60
            and p.get("bull_secondary_sizing")=="MIN_1_PRIOR_MATURE_BULL_NATR14_MEDIAN_OVER_SIGNAL_NATR14"
            and p.get("execution_cost_bp")==[20,40,80]
            and p.get("sensitivity_signals_fixed") is True and p.get("etf_controls")==["SPY","QQQ","SMH"],
            "POLICY_LOCK")
    require(p.get("reference_commit")=="3add71995a5e6c0e3683725d36b52de410e083b0"
            and p.get("inspected_history_through")=="2026-11-23"
            and p.get("suggested_sessions")==252
            and p.get("primary_endpoint")=="NET_PORTFOLIO_RETURN_DIFFERENCE_VS_INCUMBENT_20BP","SCOPE_LOCK")

def session_evidence(d,spec):
    qc,src,bridge,gap=(d[k] for k in ("qc","source","bridge","gap"))
    for x in (src,bridge,gap): governance(x)
    require(qc.get("research_only") is True and qc.get("status")=="READY"
            and qc.get("ready")==qc.get("required")==26,"STRUCTURAL_QC")
    day=spec["session"]
    require(qc.get("expected_session")==src.get("session")==bridge.get("session")==day,"SESSION_MISMATCH")
    require(src.get("version")=="daily20-source-finality-v1" and src.get("source_run_id")==str(spec["run"])
            and src.get("source_commit_sha")=="5486c46f2f7258e892899e537398a6b1070f51af","SOURCE_PROVENANCE")
    require(src.get("status")=="SOURCE_FINALITY_HOLD" and src.get("verified")==0 and src.get("required")==26
            and src.get("external_regular_close_independent_certified") is False
            and src.get("new_signals_must_be_provisional") is True,"SOURCE_HOLD")
    require(bridge.get("version")=="daily20-price-basis-bridge-v1"
            and bridge.get("research_price_certified")==0 and bridge.get("independent_adjustment_factors_certified")==0,
            "FACTOR_HOLD")
    require(gap.get("version")=="daily20-issuer-ca-gap-audit-v1"
            and gap.get("status")=="ISSUER_DISTRIBUTIONS_2_EVENTS_HOLD"
            and gap.get("both_archived_sources_verified") is False
            and gap.get("issuer_payments_certified")==0 and gap.get("source_finality_verified")==0,
            "GAP_HOLD")
    events=gap.get("events")
    require(isinstance(events,list) and len(events)==2 and
            {(x.get("symbol"),x.get("ex_date")) for x in events}=={("QQQ","2018-06-18"),("QLD","2023-09-20")},
            "ISSUER_EVENT_SET")
    require(all(x.get("actual_payment_certified") is False and x.get("research_hold") is True for x in events),"ISSUER_PROMOTION")
    missing=[x["symbol"]+"|"+x["ex_date"] for x in events if x.get("archived_evidence_status")!="SOURCE_BYTES_AND_ANCHORS_VERIFIED_PAYMENT_UNCERTIFIED"]
    require(missing==["QQQ|2018-06-18"],"MISSING_SOURCE_SET")
    return dict(session=day,run_id=spec["run"],structural_ready=26,required=26,
        reference_coverage=src["reference_coverage"],primary_M_references=bridge["raw_primary_M_auction_reference_count"],
        certified_close=0,certified_factor=0,factor_required=25,issuer_source_missing=missing)

def audit(root,manifest,proposal):
    validate_proposal(proposal)
    require(manifest.get("schema")=="kalman-preflight-evidence-20261203-v1" and manifest.get("snapshot_only") is True,"SNAPSHOT_SCOPE")
    specs=manifest["artifacts"]
    require(tuple(s["folder"] for s in specs)==FOLDERS,"ARTIFACT_SCOPE")
    docs={};n=0
    for s in specs:
        docs[s["folder"]]={k:load_member(root/s["folder"],pattern,sha) for k,(pattern,sha) in s["members"].items()}
        n+=len(s["members"])
    require(n==11,"MEMBER_COVERAGE")
    days=[session_evidence(docs[s["folder"]],s) for s in specs[:2]]
    require([d["reference_coverage"] for d in days]==[26,0],"REFERENCE_COVERAGE")
    ops=docs["ops"]["ops"];wd=docs["watchdog"]["watchdog"];hist=docs["history"]["history"]
    governance(ops);governance(wd)
    require(hist.get("research_only") is True and hist.get("production_writes") is False
            and hist.get("approved_live") is False and hist.get("source_finality_certified") is False
            and hist.get("new_holdout") is False,"HISTORY_SCOPE")
    require(hist.get("schema")=="kalman-frozen-strategy-attribution-v1" and len(hist.get("scenarios",[]))==384
            and hist.get("prior_parity")==48 and hist.get("etf_fill_key_matches")==144,"HISTORY_PARITY")
    require(ops.get("schema")=="kalman-daily20-ops-readiness-v1" and ops.get("source_run_id")==days[-1]["run_id"]
            and ops.get("source_session")==days[-1]["session"] and ops.get("operational_status")=="FAIL"
            and ops.get("research_status")=="HOLD" and ops.get("source_certified")==0
            and ops.get("drive_readback_verified") is False and ops.get("independent_same_session_replay_status")=="NEW_SESSION_FIRST_SEAL_MISSING",
            "OPS_PROVENANCE")
    require("forward_settled" in ops and ops["forward_settled"] is None,"UNEXPECTED_SETTLEMENT_STATE")
    q=manifest["schedule_query"]
    require(q["utc_day"]=="2026-12-02" and q["main_schedule_run_ids"]==[]
            and q["scope"]=="AT_QUERY_TIME_NOT_PERMANENT_ABSENCE"
            and wd.get("target_utc_date")==q["utc_day"] and wd.get("status")=="FAIL"
            and wd.get("scientific_approval")=="HOLD","WATCHDOG_SCOPE")
    gates={"historical_replay":"PASS_HISTORICAL_ONLY","structural_qc":"PASS_SNAPSHOT_ONLY",
           "independent_regular_close":"HOLD","entry_open_and_adjustment_basis":"HOLD",
           "scheduled_delivery":"FAIL","first_seal_and_replay":"UNVERIFIED",
           "point_in_time_training_and_listing":"UNVERIFIED","independent_evaluator_and_journal":"PENDING",
           "registered_dates_sample_multiplicity_approval":"PENDING","new_prospective_validation":"NOT_STARTED"}
    return dict(schema="kalman-validation-preflight-snapshot-v1",snapshot_only=True,audit_success=True,
                research_only=True,production_writes=False,live_execution=False,strategy_promoted=False,
                capture_authorized=False,scientific_approval="HOLD",status="NOT_READY",
                input_members_verified=n,source_sessions=days,prior_scenarios=384,prior_etf_key_matches=144,
                gates=gates,passed_snapshot_gates=2,total_gates=len(gates),
                original_forward_settled=ops["forward_settled"],new_proposed_study_admitted_sessions=0,
                schedule_query=q,watchdog_problem_codes=wd["problem_codes"],operational_failures=ops["operational_failures"],
                notes=["Not a current live readiness claim; evidence is pinned to the stated runs and query.",
                       "Unknown existing forward settlement is not zero; proposed new study has not started.",
                       "Structure QC and reference observations are not certification.",
                       "Even a successful snapshot audit cannot grant permission to capture, deploy or trade."])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--out",required=True)
    a=p.parse_args()
    r=audit(Path(a.root),json.loads((HERE/"EVIDENCE.json").read_text()),json.loads((HERE/"PROPOSAL.json").read_text()))
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("PREFLIGHT_SNAPSHOT_OK",r["input_members_verified"],r["passed_snapshot_gates"],"/",r["total_gates"],r["status"])
if __name__=="__main__":main()
