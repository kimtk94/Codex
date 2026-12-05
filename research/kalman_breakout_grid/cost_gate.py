"""Training-only paired cost-gate experiment; no strategy selection or order API."""
import argparse
import json
import math
from pathlib import Path

from adaptive_pilot import prior_atr, COST_PROFILES
from baseline import Tick, Config, simulate, load_ticks
from backfill_resume import validate_restore
from backfill_plan import build_plan

THRESHOLDS = (0., 1., 2., 4.)
DESIGN_FEE, DESIGN_SLIP = COST_PROFILES[0]


def ratio(atr, spread, fee, slip):
    if not all(math.isfinite(x) and x >= 0 for x in (atr, spread, fee, slip)):
        raise ValueError("invalid cost gate input")
    cost = spread + 2 * (fee + slip)
    return atr / cost if cost > 0 else None


def paired(ticks, thresholds=THRESHOLDS):
    base = (ticks[0].bid + ticks[0].ask) / 2
    norm = [Tick(t.ts, t.bid / base * 10000, t.ask / base * 10000) for t in ticks]
    if len({int(t.ts // 60) for t in norm}) < 55:
        raise ValueError("hour coverage HOLD")
    atr = prior_atr(norm)
    if not atr:
        raise ValueError("ATR warmup HOLD")
    results = []
    for fee, slip in COST_PROFILES:
        for threshold in thresholds:
            counts = dict(warmup=0, gate_reject=0, gate_allow=0)
            cfg = Config(2., 11, 1., fee, slip, 10., 10., 300., 120., .25, 11, 120000.)

            def step_at(t):
                a = atr.get(int(t.ts // 60))
                if a is None:
                    counts["warmup"] += 1
                    return None
                spread = t.ask - t.bid
                value = ratio(a, spread, DESIGN_FEE, DESIGN_SLIP)
                if threshold > 0 and (value is None or value < threshold):
                    counts["gate_reject"] += 1
                    return None
                counts["gate_allow"] += 1
                # Same frozen design in every variant, including cost stress.
                return max(.25, a, 4 * spread, 8 * (DESIGN_FEE + DESIGN_SLIP))

            result = simulate(norm, cfg, step_at=step_at)
            if result["warmup_skips"] != counts["warmup"] + counts["gate_reject"]:
                raise ValueError("gate accounting HOLD")
            if result["placements"] != len(result["baskets"]) + result["empty_closes"]:
                raise ValueError("placement accounting HOLD")
            fills = result["fills"]
            results.append(dict(threshold=threshold, fee=fee, slip=slip,
                                pnl=result["net_pnl"], fills=fills,
                                placements=result["placements"],
                                filled_baskets=len(result["baskets"]),
                                trade_status="TRADED" if fills else
                                "NO_FILL" if result["placements"] else "NO_PLACEMENT",
                                max_drawdown=result["max_drawdown"], **counts))
    return results


def report(root):
    root = Path(root)
    coverage = validate_restore(root)
    rows = []
    for row in build_plan()["rows"]:
        if row["split"] != "train":
            continue
        h, s = row["hour_utc"], row["symbol"]
        path = root / "train" / s / h / (h + ".csv")
        if not path.exists():
            continue
        try:
            values = paired(list(load_ticks(path)))
            rows.append(dict(row, status="EXPLORATORY_ONLY", scenarios=values))
        except (ValueError, IndexError, OSError) as exc:
            rows.append(dict(row, status="HOLD", error=str(exc)))
    if len(rows) != coverage["reusable_uncertified"]:
        raise ValueError("training archive count mismatch")
    groups = {}
    for row in rows:
        if row["status"] != "EXPLORATORY_ONLY":
            continue
        for v in row["scenarios"]:
            groups.setdefault((row["symbol"], v["fee"], v["slip"], v["threshold"]), []).append(v)
    summary = []
    for (s, fee, slip, threshold), vals in sorted(groups.items()):
        ctrl = groups[(s, fee, slip, 0.)]
        pnl = sum(v["pnl"] for v in vals)
        fills = sum(v["fills"] for v in vals)
        summary.append(dict(symbol=s, fee=fee, slip=slip, threshold=threshold,
                            hours=len(vals), fills=fills,
                            traded_hours=sum(v["fills"] > 0 for v in vals),
                            no_trade_hours=sum(v["fills"] == 0 for v in vals),
                            sum_independent_hour_pnl=pnl,
                            delta_vs_control=pnl - sum(v["pnl"] for v in ctrl),
                            mean_pnl_per_fill=pnl / fills if fills else None,
                            gate_reject=sum(v["gate_reject"] for v in vals)))
    return dict(status="EXPLORATORY_ONLY", source_coverage=coverage,
                design_fee=DESIGN_FEE, design_slip=DESIGN_SLIP,
                thresholds=THRESHOLDS, rows=rows, aggregate=summary,
                note="Training only; no-trade is not success; independent hour PnL is not portfolio return. Gate checks new placements only, not resting orders. No parameter selected.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    result = report(a.root)
    a.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print("COST_GATE_SUMMARY " + json.dumps(result["aggregate"], allow_nan=False))
