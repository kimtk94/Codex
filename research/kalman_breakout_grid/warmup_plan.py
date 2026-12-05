"""Quote-blind training-only warmup inventory; no fetching or trading."""
import hashlib
import json
from datetime import datetime, timedelta
from backfill_plan import build_plan, canonical_bytes, PILOT_DATES

VERSION = "training-warmup-120m-v1"
WARMUP_HOURS = 2

def build_warmup_plan():
    original = build_plan()
    blocks, hours = [], {}
    for row in original["rows"]:
        if row["split"] != "train":
            continue
        target = datetime.strptime(row["hour_utc"], "%Y-%m-%dT%H")
        prior = [target - timedelta(hours=i) for i in range(WARMUP_HOURS, 0, -1)]
        stamps = [t.strftime("%Y-%m-%dT%H") for t in prior]
        blocked = [t.strftime("%Y-%m-%dT%H") for t in prior
                   if t.year != target.year or t.weekday() >= 5
                   or t.date().isoformat() in PILOT_DATES]
        block = dict(row, warmup_hours_utc=stamps, blocked_hours_utc=blocked,
                     status="HOLD_CALENDAR" if blocked else "PLANNED_UNVERIFIED")
        blocks.append(block)
        if blocked:
            continue
        for stamp in stamps:
            key = (row["provider"], row["instrument_class"], row["symbol"], stamp)
            hours[key] = dict(row, hour_utc=stamp, status="PLANNED_UNVERIFIED",
                              role="WARMUP_ONLY")
    return dict(version=VERSION, original_plan_sha256=hashlib.sha256(canonical_bytes(original)).hexdigest(),
                status="EXPLORATORY_ONLY", warmup_minutes=120,
                blocks=blocks, warmup_quotes=[hours[k] for k in sorted(hours)],
                note="No network, no validation/OOS data access. Weekday UTC policy is conservative, not market-hours certification. Missing or discontinuous quotes must HOLD; warmup is not a scored interval. 120 minutes is a candidate, not validated sufficiency.")

if __name__ == "__main__":
    print(json.dumps(build_warmup_plan(), sort_keys=True, allow_nan=False))
