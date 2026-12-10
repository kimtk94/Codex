"""KALMAN Trend v2: point-in-time walk-forward selection. See PROTOCOL_V2.md.

At the first session of each calendar year Y, every candidate is backtested on
prices TRUNCATED to the last session of Y-1 and scored by its trailing
5-year Sharpe. The best candidate then makes the monthly decisions in Y, each
computed from prices truncated to that decision date. No input after a
decision date can reach that decision.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math

import numpy as np
import pandas as pd

from data import CORE, EXTENDED, build
from strategy import Config, backtest, metrics, static_weights, target_weights

FIRST_YEAR = 2010
LOOKBACK_YEARS = 5
SIGNALS = [("kalman", 126), ("kalman", 252), ("kalman", 504), ("sma", 210)]
VOL_TARGETS = [0.08, 0.10, 0.12]
UNIVERSES = {"core4": CORE, "ext13": EXTENDED}


def candidates():
    for (sig, P), vt, (uname, _) in itertools.product(SIGNALS, VOL_TARGETS, UNIVERSES.items()):
        yield {"id": f"{sig}{P}_vt{int(vt*100)}_{uname}", "signal": sig,
               "cutoff": P, "vol_target": vt, "universe": uname}


def cfg_of(c) -> Config:
    return Config(signal=c["signal"], cutoff_period=c["cutoff"], vol_target=c["vol_target"])


def sharpe(r: pd.Series) -> float:
    sd = r.std(ddof=1)
    return float(r.mean() / sd * math.sqrt(252)) if sd > 0 else float("-inf")


def select(prices, cash, year, cost_bps):
    """Pick the candidate using only data up to the last session before `year`."""
    end = prices.index[prices.index < pd.Timestamp(f"{year}-01-01")][-1]
    p = prices.loc[:end]
    c_ = cash.loc[:end]
    lo = pd.Timestamp(f"{year - LOOKBACK_YEARS}-01-01")
    scores = {}
    for c in candidates():
        sub = p[UNIVERSES[c["universe"]]]
        dec = target_weights(sub, cfg_of(c))
        if dec.empty:
            continue
        daily = backtest(sub, dec, cost_bps, c_)
        window = daily["ret"].loc[lo:]
        if len(window) >= 252 * 2:
            scores[c["id"]] = sharpe(window)
    best = max(sorted(scores), key=lambda k: scores[k])  # ties -> alphabetical
    return best, end, scores


def decisions_for_year(prices, cand, year):
    """Monthly decisions in `year`, each from prices truncated at its date."""
    sub = prices[UNIVERSES[cand["universe"]]]
    in_year = sub.index[sub.index.year == year]
    if len(in_year) == 0:
        return pd.DataFrame()
    month_ends = pd.Series(in_year, index=in_year).groupby(in_year.to_period("M")).max()
    rows = {}
    for d in month_ends:
        dec = target_weights(sub.loc[:d], cfg_of(cand))
        if not dec.empty and dec.index[-1] == d:
            rows[d] = dec.iloc[-1]
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0)


def walk_forward(prices, cash, cost_bps, last_year=None):
    last_year = last_year or prices.index[-1].year
    by_id = {c["id"]: c for c in candidates()}
    log, parts = [], []
    # The decision on the last session of Y-1 belongs to the year-(Y-1) model;
    # selection for Y is made after that close, so it trades from Y onward.
    for y in range(FIRST_YEAR, last_year + 1):
        best, cutoff, scores = select(prices, cash, y, cost_bps)
        log.append({"year": y, "selected": best, "data_through": str(cutoff.date()),
                    "score": round(scores[best], 3),
                    "runner_up": max(sorted(k for k in scores if k != best), key=scores.get),
                    "ties_with_selected": sorted(k for k in scores if k != best and scores[k] == scores[best])})
        parts.append(decisions_for_year(prices, by_id[best], y))
    dec = pd.concat(parts).sort_index()
    return dec, log


def criteria(p10, p25, spy):
    checks = {
        "sharpe_gt_spy": p10["sharpe"] > spy["sharpe"],
        "mdd_within_60pct_spy": abs(p10["max_drawdown"]) <= 0.6 * abs(spy["max_drawdown"]),
        "cagr_ge_spy_minus_4pp": p10["cagr"] >= spy["cagr"] - 0.04,
        "at_25bp_sharpe_gt_spy": p25["sharpe"] > spy["sharpe"],
        "at_25bp_mdd_within_60pct_spy": abs(p25["max_drawdown"]) <= 0.6 * abs(spy["max_drawdown"]),
    }
    checks["H2_PASS"] = all(checks.values())
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv-prices")
    ap.add_argument("--csv-cash")
    ap.add_argument("--out")
    args = ap.parse_args()
    prices, cash, manifest = build(args.csv_prices, args.csv_cash)

    periods = {"oos_2010_2026": ("2010-01-01", None),
               "oos_2010_2019": ("2010-01-01", "2019-12-31"),
               "oos_2020_2026": ("2020-01-01", None)}

    def run(dec, cost, cols=None):
        sub = prices if cols is None else prices[cols]
        daily = backtest(sub, dec.reindex(columns=sub.columns).fillna(0.0), cost, cash)
        return {k: metrics(daily, a, b) for k, (a, b) in periods.items()}

    report = {"manifest": manifest}
    dec10, log = walk_forward(prices, cash, 10.0)
    report["selection_log"] = log
    report["H2_walkforward_10bp"] = run(dec10, 10.0)
    dec25, log25 = walk_forward(prices, cash, 25.0)
    report["H2_walkforward_25bp"] = run(dec25, 25.0)
    report["selection_log_25bp"] = log25

    start = dec10.index[0]
    v1 = target_weights(prices[CORE], Config())
    bench = {
        "spy_buy_hold": static_weights(prices, {"SPY": 1.0}).loc[start:],
        "60_40_spy_tlt": static_weights(prices, {"SPY": 0.6, "TLT": 0.4}).loc[start:],
        "equal_weight_core4": static_weights(prices, {s: 0.25 for s in CORE}).loc[start:],
        "v1_fixed_with_tbill_cash": v1.loc[start:],
    }
    report["benchmarks"] = {k: run(d, 10.0) for k, d in bench.items()}
    spy = report["benchmarks"]["spy_buy_hold"]["oos_2010_2026"]
    report["criteria"] = criteria(report["H2_walkforward_10bp"]["oos_2010_2026"],
                                  report["H2_walkforward_25bp"]["oos_2010_2026"], spy)
    text = json.dumps(report, indent=1, default=str)
    print("KALMAN_TREND_V2_REPORT_BEGIN")
    print(text)
    print("KALMAN_TREND_V2_REPORT_END")
    if args.out:
        open(args.out, "w").write(text)


if __name__ == "__main__":
    main()
