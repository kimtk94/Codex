"""Training quote diagnostics; no strategy selection or price certification."""
import argparse
import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path

from backfill_plan import build_plan
from backfill_resume import validate_restore
from baseline import load_ticks


def metrics(ticks, start):
    if not ticks:
        raise ValueError("empty quote sample")
    times = [t.ts for t in ticks]
    mids = [(t.bid + t.ask) / 2 for t in ticks]
    spreads = [(t.ask - t.bid) / m * 10000 for t, m in zip(ticks, mids)]
    if any(not math.isfinite(v) or v < 0 for v in spreads):
        raise ValueError("invalid spread")
    gaps = [b - a for a, b in zip(times, times[1:])]
    if any(g < 0 for g in gaps) or times[0] < start or times[-1] >= start + 3600:
        raise ValueError("timestamp order or bounds")
    covered = len({int((t - start) // 60) for t in times})
    boundary = max(times[0] - start, start + 3600 - times[-1])
    max_gap = max([boundary, *gaps])
    spread = statistics.median(spreads)
    range_bp = (max(mids) - min(mids)) / mids[0] * 10000
    return dict(ticks=len(times), minute_coverage=covered,
                max_internal_gap_seconds=max(gaps, default=None),
                max_gap_including_edges_seconds=max_gap,
                same_timestamp_pairs=sum(g == 0 for g in gaps),
                median_spread_bps=spread,
                p95_spread_bps=sorted(spreads)[math.ceil(.95 * len(spreads)) - 1],
                mid_range_bps=range_bp,
                range_to_median_spread=range_bp / spread if spread > 0 else None,
                coverage_flag="HOLD_SPARSE" if covered < 55 or max_gap > 120 else "PILOT_COVERAGE_ONLY")


def report(root):
    root = Path(root)
    counts = validate_restore(root)
    rows = []
    for row in build_plan()["rows"]:
        if row["split"] != "train":
            continue
        h, s = row["hour_utc"], row["symbol"]
        path = root / "train" / s / h / (h + ".csv")
        if not path.exists():
            continue
        start = datetime.strptime(h, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp()
        rows.append(dict(row, **metrics(list(load_ticks(path)), start),
                         data_status="UNCERTIFIED"))
    if len(rows) != counts["reusable_uncertified"]:
        raise ValueError("restored count mismatch")
    return dict(status="EXPLORATORY_ONLY", counts=counts,
                total_ticks=sum(r["ticks"] for r in rows), rows=rows,
                note="Range is ex-post diagnostic, not a tradable return or a causal feature.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    result = report(a.root)
    a.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print("QUOTE_QUALITY " + json.dumps(result, allow_nan=False))
