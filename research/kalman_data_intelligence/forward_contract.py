"""Offline prospective evidence contract. No new signal, journal or market order."""
import hashlib,json,datetime as dt
import math

def utc(s):
    d=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("TIMEZONE_REQUIRED")
    return d.astimezone(dt.timezone.utc)

def digest(row):
    a={k:v for k,v in row.items() if k!="sha256"}
    return hashlib.sha256(json.dumps(a,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def hash_ok(s):
    return isinstance(s,str) and len(s)==64 and all(c in "0123456789abcdef" for c in s)

def validate(rows,external_receipts):
    """Validate structure and timing against caller-supplied receipt metadata.
    Receipts are NOT authenticated by this offline function; no acceptance promotion.
    """
    prev="0"*64;last_time=None;sealed={};settled=set()
    for r in rows:
        if r.get("previous_sha256")!=prev or r.get("sha256")!=digest(r):raise ValueError("BROKEN_CHAIN")
        t=utc(r["recorded_at"])
        if last_time is not None and t<last_time:raise ValueError("NON_MONOTONIC_RECORD_TIME")
        receipt=external_receipts.get(r["receipt_id"])
        if receipt is None or receipt.get("record_sha256")!=r["sha256"] or utc(receipt["captured_at"])!=t:raise ValueError("MISSING_EXTERNAL_CAPTURE_METADATA")
        key=r["signal_id"]
        if r["kind"]=="seal":
            if key in sealed or key in settled:raise ValueError("DUPLICATE_SIGNAL")
            observed=utc(r["observed_close"]);open_at=utc(r["planned_open"]);exit_at=utc(r["planned_exit"])
            if not observed<=t<open_at<exit_at:raise ValueError("LATE_OR_INVALID_SEAL")
            if not hash_ok(r["model_sha256"]) or not hash_ok(r["data_sha256"]):raise ValueError("MISSING_PINNED_PROVENANCE")
            p=r["probability"]
            if not isinstance(p,(int,float)) or not math.isfinite(p) or not 0<=p<=1:raise ValueError("INVALID_SCORE")
            sealed[key]=r
        elif r["kind"]=="settle":
            if key not in sealed or key in settled:raise ValueError("NO_UNIQUE_SEAL")
            s=sealed[key]
            if r["seal_sha256"]!=s["sha256"] or t<utc(s["planned_exit"]):raise ValueError("PREMATURE_OR_UNLINKED_OUTCOME")
            if not hash_ok(r["outcome_source_sha256"]):raise ValueError("MISSING_OUTCOME_PROVENANCE")
            if not math.isfinite(float(r["net_return"])):raise ValueError("NONFINITE_OUTCOME")
            settled.add(key)
        else:raise ValueError("UNKNOWN_EVENT")
        prev=r["sha256"];last_time=t
    return {"structure_valid":True,"sealed":len(sealed),"settled":len(settled),"external_receipt_authentication":"NOT_PERFORMED","scientific_acceptance":"HOLD","live_signals_generated":0}
