"""Frozen, quote-blind sampling plan for research only.

This is a candidate-hour inventory, not certified market coverage or a
continuous backtest. Do not replace missing hours after viewing outcomes.
Run: python research/kalman_breakout_grid/backfill_plan.py
"""
import calendar
import hashlib
import json
from datetime import date

VERSION = "matched-utc-v1"
HOURS = (1, 10, 15)  # UTC strata, not exchange-session/DST assertions.
# Same provider quotes as the existing pilot, not interchangeable with spot/futures.
SYMBOLS = {"XAUUSD": "broker_quote", "EURUSD": "broker_quote",
           "USDJPY": "broker_quote", "BTCUSD": "crypto_cfd_quote",
           "ETHUSD": "crypto_cfd_quote"}
PILOT_DATES = frozenset(("2024-01-15", "2024-06-12", "2024-10-18"))
# January 2025 and January 2026 are excluded embargo months.
PERIODS = (("train", 2024, 1, 12), ("validation", 2025, 2, 12),
           ("oos", 2026, 2, 10))


def sample_date(year, month, half):
    """Pick a weekday by a fixed hash before accessing price/availability."""
    last = calendar.monthrange(year, month)[1]
    days = range(1, 16) if half == 1 else range(16, last + 1)
    candidates = [date(year, month, d) for d in days]
    candidates = [d for d in candidates if d.weekday() < 5
                  and d.isoformat() not in PILOT_DATES]
    return min(candidates, key=lambda d: (
        hashlib.sha256((VERSION + "|" + d.isoformat()).encode()).hexdigest(), d))


def build_plan():
    rows = []
    for split, year, first, last in PERIODS:
        for month in range(first, last + 1):
            for half in (1, 2):
                day = sample_date(year, month, half)
                for hour in HOURS:
                    for symbol, instrument in SYMBOLS.items():
                        rows.append({
                            "split": split, "symbol": symbol,
                            "instrument_class": instrument,
                            "provider": "Dukascopy",
                            "hour_utc": f"{day.isoformat()}T{hour:02d}",
                            "status": "PLANNED_UNVERIFIED",
                        })
    return {"version": VERSION,
            "purpose": "matched sparse UTC-hour pilot; not continuous coverage",
            "missing_policy": "record HOLD; no replacement or imputed quotes",
            "calendar_policy": "weekdays only; holidays and availability unverified",
            "oos_policy": "freeze strategy before reading OOS quotes; retrospective, not prospective",
            "rows": rows}


def canonical_bytes(plan):
    return (json.dumps(plan, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("utf-8")


if __name__ == "__main__":
    print(canonical_bytes(build_plan()).decode("utf-8"), end="")
