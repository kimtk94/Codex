"""Completed-minute MACD/RSI/ADX ablation for training-only grid research."""
import argparse
import json
import math
from pathlib import Path
from baseline import Tick, Config, simulate, load_ticks
from adaptive_pilot import prior_atr, COST_PROFILES
from cost_gate import ratio, DESIGN_FEE, DESIGN_SLIP
from backfill_resume import validate_restore
from backfill_plan import build_plan

RULES = ("control", "macd", "rsi", "adx", "all",
         "cost2", "cost2_macd", "cost2_rsi", "cost2_adx", "cost2_all")


def ema(values, n):
    if len(values) < n:
        raise ValueError("EMA warmup")
    result = [sum(values[:n]) / n]
    for v in values[n:]:
        result.append(result[-1] + 2 / (n + 1) * (v - result[-1]))
    return result


def wilder(values, n=14):
    if len(values) < n:
        raise ValueError("Wilder warmup")
    result = [sum(values[:n]) / n]
    for v in values[n:]:
        result.append((result[-1] * (n - 1) + v) / n)
    return result


def indicators(bars):
    """OHLC mid quotes, standard periods, SMA seeds; no current bar."""
    closes = [b[3] for b in bars]
    fast, slow = ema(closes, 12), ema(closes, 26)
    line = [f - z for f, z in zip(fast[14:], slow)]
    hist = line[-1] - ema(line, 9)[-1]
    changes = [b - a for a, b in zip(closes, closes[1:])]
    gain = wilder([max(x, 0) for x in changes])[-1]
    loss = wilder([max(-x, 0) for x in changes])[-1]
    rsi = 100 * gain / (gain + loss) if gain + loss else 50.
    tr, plus, minus = [], [], []
    for a, b in zip(bars, bars[1:]):
        u, d = b[1] - a[1], a[2] - b[2]
        tr.append(max(b[1] - b[2], abs(b[1] - a[3]), abs(b[2] - a[3])))
        plus.append(u if u > max(d, 0) else 0.)
        minus.append(d if d > max(u, 0) else 0.)
    dx = []
    for t, p, m in zip(wilder(tr), wilder(plus), wilder(minus)):
        dx.append(100 * abs(p - m) / (p + m) if t > 0 and p + m > 0 else 0.)
    return dict(macd=line[-1], hist=hist, rsi=rsi, adx=wilder(dx)[-1])


def prior_features(ticks):
    bars = {}
    for t in ticks:
        m = int(t.ts // 60)
        v = (t.bid + t.ask) / 2
        if m not in bars:
            bars[m] = [v, v, v, v]
        else:
            b = bars[m]
            b[1], b[2], b[3] = max(b[1], v), min(b[2], v), v
    result, history = {}, []
    for m in sorted(bars):
        if m - 1 not in bars:
            history = []
        if len(history) >= 34:
            result[m] = indicators(history)
        history.append(bars[m])
    return result


def passes(rule, f, cost):
    macd = f["macd"] * f["hist"] > 0
    rsi = f["rsi"] <= 40 or f["rsi"] >= 60
    adx = f["adx"] >= 25
    flags = dict(control=True, macd=macd, rsi=rsi, adx=adx,
                 all=macd and rsi and adx)
    if rule.startswith("cost2"):
        return cost is not None and cost >= 2 and flags[rule[6:] or "control"]
    return flags[rule]


def paired(ticks, rules=RULES):
    if not ticks or any(not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask))
                        or not 0 < t.bid <= t.ask for t in ticks):
        raise ValueError("invalid quotes")
    base = (ticks[0].bid + ticks[0].ask) / 2
    norm = [Tick(t.ts, t.bid / base * 10000, t.ask / base * 10000) for t in ticks]
    if len({int(t.ts // 60) for t in norm}) < 55:
        raise ValueError("coverage HOLD")
    feats, atr = prior_features(norm), prior_atr(norm)
    if not set(feats) & set(atr):
        raise ValueError("common warmup HOLD")
    out = []
    for fee, slip in COST_PROFILES:
        for rule in rules:
            counts = dict(warmup=0, rejected=0, allowed=0)
            cfg = Config(2., 11, 1., fee, slip, 10., 10., 300., 120., .25, 11, 120000.)

            def step_at(t):
                minute = int(t.ts // 60)
                f, a = feats.get(minute), atr.get(minute)
                if f is None or a is None:
                    counts["warmup"] += 1
                    return None
                spread = t.ask - t.bid
                if not passes(rule, f, ratio(a, spread, DESIGN_FEE, DESIGN_SLIP)):
                    counts["rejected"] += 1
                    return None
                counts["allowed"] += 1
                return max(.25, a, 4 * spread, 8 * (DESIGN_FEE + DESIGN_SLIP))

            v = simulate(norm, cfg, step_at=step_at)
            if v["warmup_skips"] != counts["warmup"] + counts["rejected"]:
                raise ValueError("gate accounting HOLD")
            out.append(dict(rule=rule, fee=fee, slip=slip, pnl=v["net_pnl"],
                            fills=v["fills"], placements=v["placements"],
                            status="TRADED" if v["fills"] else "NO_FILL" if v["placements"] else "NO_PLACEMENT",
                            **counts))
    return out


def report(root):
    root = Path(root)
    coverage = validate_restore(root)
    rows = []
    groups = {}
    for row in build_plan()["rows"]:
        if row["split"] != "train":
            continue
        h, s = row["hour_utc"], row["symbol"]
        p = root / "train" / s / h / (h + ".csv")
        if not p.exists():
            continue
        try:
            vals = paired(list(load_ticks(p)))
        except (ValueError, OSError) as exc:
            rows.append(dict(row, status="HOLD", error=str(exc)))
            continue
        rows.append(dict(row, status="EXPLORATORY_ONLY", scenarios=vals))
        for v in vals:
            groups.setdefault((s, v["fee"], v["slip"], v["rule"]), []).append(v)
    if len(rows) != coverage["reusable_uncertified"]:
        raise ValueError("coverage mismatch")
    summary = []
    for (s, fee, slip, rule), vals in sorted(groups.items()):
        control = groups[(s, fee, slip, "control")]
        parent = groups[(s, fee, slip, "cost2")] if rule.startswith("cost2_") else control
        pnl, fills = sum(v["pnl"] for v in vals), sum(v["fills"] for v in vals)
        summary.append(dict(symbol=s, fee=fee, slip=slip, rule=rule,
                            hours=len(vals), pnl=pnl, fills=fills,
                            traded_hours=sum(v["fills"] > 0 for v in vals),
                            delta_control=pnl-sum(v["pnl"] for v in control),
                            delta_parent=pnl-sum(v["pnl"] for v in parent),
                            mean_pnl_per_fill=pnl/fills if fills else None))
    return dict(status="EXPLORATORY_ONLY", coverage=coverage, rows=rows, aggregate=summary,
                note="Common 34 completed minute warmup, isolated hours, nondirectional gates only, no selection; PnL not portfolio return. Indicator initialization remains short.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    result = report(a.root)
    a.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print("INDICATOR_ABLATION " + json.dumps(result["aggregate"], allow_nan=False))
