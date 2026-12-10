"""Run KALMAN Trend v1 on public adjusted daily closes and print a JSON report.

Usage: python run.py --stage dev|holdout [--csv prices.csv] [--out report.json]
The dev stage reports 2010-2019 only. The holdout stage additionally reports
2020-latest once, with the pre-registered success criteria from PROTOCOL.md.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import sys

import pandas as pd

from strategy import Config, backtest, metrics, static_weights, target_weights

SYMBOLS = ["SPY", "QQQ", "TLT", "GLD"]
DATA_START = "2005-01-01"
DEV = ("2010-01-01", "2019-12-31")
HOLDOUT_START = "2020-01-01"


def load_prices(csv: str | None) -> pd.DataFrame:
    if csv:
        df = pd.read_csv(csv, index_col=0, parse_dates=True)
    else:
        import yfinance as yf
        raw = yf.download(SYMBOLS, start=DATA_START, auto_adjust=True,
                          progress=False, threads=False)
        df = raw["Close"]
    df = df[SYMBOLS].sort_index()
    df = df[~df.index.duplicated()]
    df = df.dropna(how="all")
    if df.isna().any().any():
        bad = df.isna().sum()
        print("WARNING missing closes:", bad[bad > 0].to_dict(), file=sys.stderr)
    if (df <= 0).any().any():
        raise SystemExit("non-positive price")
    return df


def fingerprint(df: pd.DataFrame) -> dict:
    blob = df.round(6).to_csv().encode()
    return {"rows": len(df), "first": str(df.index[0].date()),
            "last": str(df.index[-1].date()),
            "sha256": hashlib.sha256(blob).hexdigest()}


def periods(stage: str):
    out = {"dev": DEV}
    if stage == "holdout":
        out["holdout"] = (HOLDOUT_START, None)
    return out


def evaluate(prices, decisions, cost, stage):
    daily = backtest(prices, decisions, cost)
    return {name: metrics(daily, a, b) for name, (a, b) in periods(stage).items()}


def criteria(primary10, primary25, spy):
    p, s, p25 = primary10["holdout"], spy["holdout"], primary25["holdout"]
    checks = {
        "sharpe_gt_spy": p["sharpe"] > s["sharpe"],
        "mdd_within_60pct_spy": abs(p["max_drawdown"]) <= 0.6 * abs(s["max_drawdown"]),
        "cagr_ge_spy_minus_4pp": p["cagr"] >= s["cagr"] - 0.04,
        "at_25bp_sharpe_gt_spy": p25["sharpe"] > s["sharpe"],
        "at_25bp_mdd_within_60pct_spy": abs(p25["max_drawdown"]) <= 0.6 * abs(s["max_drawdown"]),
    }
    checks["H1_PASS"] = all(checks.values())
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", choices=["dev", "holdout"], required=True)
    ap.add_argument("--csv")
    ap.add_argument("--out")
    args = ap.parse_args()

    prices = load_prices(args.csv)
    primary = Config()
    report = {"stage": args.stage, "data": fingerprint(prices), "primary_config": primary.__dict__}

    report["primary"] = evaluate(prices, target_weights(prices, primary), 10.0, args.stage)
    primary25 = evaluate(prices, target_weights(prices, primary), 25.0, args.stage)
    report["primary_25bp"] = primary25

    bench = {
        "spy_buy_hold": static_weights(prices, {"SPY": 1.0}),
        "60_40_spy_tlt": static_weights(prices, {"SPY": 0.6, "TLT": 0.4}),
        "equal_weight_4": static_weights(prices, {s: 0.25 for s in SYMBOLS}),
        "sma210_same_construction": target_weights(prices, Config(signal="sma")),
    }
    # Align benchmark start with the primary's first trade for comparability.
    first = target_weights(prices, primary).index[0]
    report["benchmarks"] = {}
    for name, dec in bench.items():
        report["benchmarks"][name] = evaluate(prices, dec.loc[first:], 10.0, args.stage)

    grid = []
    for P, vt, cost in itertools.product([126, 252, 504], [0.08, 0.10, 0.12], [10.0, 25.0]):
        cfg = Config(cutoff_period=P, vol_target=vt)
        res = evaluate(prices, target_weights(prices, cfg), cost, args.stage)
        grid.append({"cutoff": P, "vol_target": vt, "cost_bps": cost, **{
            f"{k}_{m}": v[m] for k, v in res.items() for m in ("cagr", "sharpe", "max_drawdown")}})
    report["sensitivity"] = grid

    if args.stage == "holdout":
        report["criteria"] = criteria(report["primary"], primary25,
                                      report["benchmarks"]["spy_buy_hold"])

    text = json.dumps(report, indent=1, default=str)
    print("KALMAN_TREND_V1_REPORT_BEGIN")
    print(text)
    print("KALMAN_TREND_V1_REPORT_END")
    if args.out:
        with open(args.out, "w") as f:
            f.write(text)


if __name__ == "__main__":
    main()
