"""Reproduce previously inspected frozen-history audits, never admit a new session."""
from __future__ import annotations
import argparse,json,tempfile
from pathlib import Path
import prefix_audit as pa
import candidate_audit as ca

def validate(prefix,candidate):
    expected={"archived_indicator_assembly":305340,"raw_indicator_rebuild":305340,
              "prefix_vs_raw_full":24360,"prefix_vs_archive":24360}
    for k,n in expected.items():
        v=prefix["checks"][k]
        if v["cells"]!=n or v["tolerance_fail"] or v["missing_mismatch"]:
            raise ValueError("prefix parity "+k)
    warm=prefix["checks"]["early_warmup_diagnostic"]
    if (warm["cells"],warm["missing_mismatch"],warm["tolerance_fail"])!=(600,480,480):
        raise ValueError("warmup diagnostic")
    if prefix["last_four"]!={"rows":80,"missing_labels":80,"fully_finite_feature_rows":80,"missing_features":0}:
        raise ValueError("unsettled feature coverage")
    if prefix["cutoffs"]!=58 or candidate["fold_checks"]!=120 or len(candidate["ev_folds"])!=3:
        raise ValueError("audit scope")
    if [r["mature_selected"] for r in candidate["candidate_comparisons"]]!=[439,89,1589,598]:
        raise ValueError("candidate parity")
    if [r["unsettled_selected"] for r in candidate["candidate_comparisons"]]!=[6,7,9,11]:
        raise ValueError("unsettled counts")
    if candidate["scheduled_dates_verified"]!=5430 or candidate["missing_feature_rows"]!=224:
        raise ValueError("calendar/missing scope")
    miss=candidate["missingness"]
    if (miss["missing_rows"],miss["missing_cells"],miss["by_feature"]["vix_lag"],
        miss["dates_with_missingness"],miss["all_16_symbols_missing_dates"],
        miss["vix_holiday_placeholder_dates"],miss["missing_neither_gate"])!=(224,224,224,14,14,14,224):
        raise ValueError("VIX lag diagnostic")
    if any(r["raw_missing"] or r["selected_missing"] for r in miss["policy_counts"]):
        raise ValueError("missing feature candidate scope")
    for r in (prefix,candidate):
        if not (r["research_only"] is True and r["source_finality_certified"] is False
            and r["capture_authorized"] is False and r["production_writes"] is False
            and r["live_changes"] is False and r["new_holdout"] is False):
            raise ValueError("research scope")
    return dict(schema="kalman-frozen-candidate-audit-aggregate-v1",research_only=True,
        source_finality_certified=False,capture_authorized=False,production_writes=False,
        new_holdout=False,live_changes=False,signal_sessions_admitted=0,
        prefix_checks=prefix["checks"],prefix_cutoffs=prefix["cutoffs"],last_four=prefix["last_four"],
        candidate_comparisons=candidate["candidate_comparisons"],fold_checks=120,
        ev_folds=candidate["ev_folds"],scheduled_dates_verified=5430,missingness=candidate["missingness"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",required=True);p.add_argument("--out-dir",required=True)
    a=p.parse_args();out=Path(a.out_dir);out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kalman-frozen-indicator-") as td:
        pa.configure(a.root,td)
        prefix=pa.run(out)
        candidate=ca.run(out)
        report=validate(prefix,candidate)
        (out/"aggregate.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("PORTABLE_FROZEN_AUDIT_OK",sum(r["mature_selected"] for r in report["candidate_comparisons"]),
          report["missingness"]["missing_rows"],flush=True)
if __name__=="__main__":main()
