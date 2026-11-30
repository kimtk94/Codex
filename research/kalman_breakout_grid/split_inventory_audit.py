"""Quote-blind audit of the frozen retrospective split inventory.

No prices, network access, model selection, or orders. An eligible calendar
block is not a verified session or a permission to open holdout data.
"""
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
import json

from backfill_plan import build_plan, canonical_bytes, PILOT_DATES, SYMBOLS, HOURS

PLAN_SHA256 = "8e8954445d4645bdd47342a9d1957a8a8456c86936355602629e5eae85077519"
EXPECTED = {"train": (2024, 1, 12, 360, 24, 35),
            "validation": (2025, 2, 12, 330, 22, 25),
            "oos": (2026, 2, 10, 270, 18, 30)}


def in_period(t, split):
    year, first, last, *_ = EXPECTED[split]
    return t.year == year and first <= t.month <= last


def audit(plan):
    digest = sha256(canonical_bytes(plan)).hexdigest()
    if digest != PLAN_SHA256:
        raise ValueError("frozen plan digest mismatch HOLD")
    reports, occupied = {}, {}
    for split, (_, _, _, count, dates, blocked) in EXPECTED.items():
        rows = [r for r in plan["rows"] if r["split"] == split]
        targets, warmup, days, calendar_holds = set(), set(), Counter(), []
        for row in rows:
            t = datetime.strptime(row["hour_utc"], "%Y-%m-%dT%H")
            symbol = row["symbol"]
            if (not in_period(t, split) or t.weekday() >= 5
                    or t.date().isoformat() in PILOT_DATES
                    or t.hour not in HOURS or symbol not in SYMBOLS
                    or row["provider"] != "Dukascopy"
                    or row["instrument_class"] != SYMBOLS[symbol]):
                raise ValueError("target provenance or calendar HOLD")
            key = (symbol, t)
            if key in targets:
                raise ValueError("duplicate target HOLD")
            targets.add(key)
            days[t.date()] += 1
            prior = [t - timedelta(hours=n) for n in (2, 1)]
            if any(not in_period(x, split) or x.weekday() >= 5
                   or x.date().isoformat() in PILOT_DATES for x in prior):
                calendar_holds.append(row["symbol"] + "|" + row["hour_utc"])
            else:
                warmup.update((symbol, x) for x in prior)
        if (len(targets) != count or len(days) != dates
                or set(days.values()) != {len(HOURS)*len(SYMBOLS)}
                or len(calendar_holds) != blocked):
            raise ValueError("frozen inventory mismatch HOLD")
        occupied[split] = targets | warmup
        reports[split] = dict(planned_targets=count, sampled_dates=dates,
                              calendar_hold=len(calendar_holds),
                              calendar_eligible=count-len(calendar_holds),
                              unique_warmup_hours=len(warmup),
                              calendar_hold_keys=sorted(calendar_holds))
    if sum(len([r for r in plan["rows"] if r["split"] == s])
           for s in EXPECTED) != len(plan["rows"]):
        raise ValueError("unexpected split HOLD")
    for i, a in enumerate(EXPECTED):
        for b in list(EXPECTED)[i+1:]:
            if occupied[a] & occupied[b]:
                raise ValueError("cross-split target/warmup overlap HOLD")
    return dict(status="PLAN_AUDIT_ONLY", plan_sha256=digest, splits=reports,
                cross_split_overlap=0, quote_access=False, holdout_opened=False,
                strategy_frozen=False, oos_authorized=False,
                note="Retrospective sparse blocks; calendar eligibility is not session or coverage proof. No validation/OOS access before a separate reviewed strategy freeze.")


if __name__ == "__main__":
    print(json.dumps(audit(build_plan()), sort_keys=True, indent=2))
