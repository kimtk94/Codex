"""Build the KALMAN trend research dataset from public sources, with QC.

Point-in-time notes
- ETF closes are total-return adjusted by the vendor. Adjustment rescales the
  whole past series, so it changes price levels but not the return that was
  earned on each day; returns are therefore usable without lookahead.
- Cash uses the 13-week T-bill discount yield (^IRX). The yield observed at
  close t-1 is credited on day t, so cash return is known in advance.
- Each run records per-series coverage and SHA-256 so later runs can detect
  vendor revisions. Raw bars are not committed to Git (project policy).
"""
from __future__ import annotations

import hashlib
import json
import sys

import numpy as np
import pandas as pd

CORE = ["SPY", "QQQ", "TLT", "GLD"]
EXTENDED = CORE + ["IWM", "EFA", "EEM", "IEF", "SHY", "LQD", "HYG", "DBC", "VNQ"]
CASH_TICKER = "^IRX"
DATA_START = "2004-01-01"


def download(symbols, start=DATA_START) -> pd.DataFrame:
    import yfinance as yf
    raw = yf.download(symbols, start=start, auto_adjust=True, progress=False, threads=False)
    close = raw["Close"]
    if isinstance(close, pd.Series):
        close = close.to_frame(symbols[0])
    return close.sort_index()


def qc_series(s: pd.Series, ref_index: pd.DatetimeIndex) -> dict:
    s = s.dropna()
    if s.empty:
        return {"status": "MISSING"}
    span = ref_index[(ref_index >= s.index[0]) & (ref_index <= s.index[-1])]
    missing = int(len(span.difference(s.index)))
    r = np.log(s).diff().dropna()
    big = int((r.abs() > 0.25).sum())
    status = "PASS"
    if (s <= 0).any():
        status = "FAIL_NONPOSITIVE"
    elif missing > 5:
        status = "WARN_GAPS"
    return {
        "status": status,
        "first": str(s.index[0].date()),
        "last": str(s.index[-1].date()),
        "rows": int(len(s)),
        "missing_sessions_vs_spy": missing,
        "abs_logret_gt_25pct": big,
        "sha256": hashlib.sha256(s.round(6).to_csv().encode()).hexdigest(),
    }


def build(csv_prices: str | None = None, csv_cash: str | None = None):
    """Return (prices, cash_daily_return, manifest)."""
    if csv_prices:
        prices = pd.read_csv(csv_prices, index_col=0, parse_dates=True)
        irx = (pd.read_csv(csv_cash, index_col=0, parse_dates=True).iloc[:, 0]
               if csv_cash else None)
    else:
        prices = download(EXTENDED)
        irx = download([CASH_TICKER]).iloc[:, 0]
    prices = prices[[c for c in EXTENDED if c in prices.columns]]
    prices = prices[~prices.index.duplicated()].dropna(how="all")
    ref = prices["SPY"].dropna().index
    prices = prices.reindex(ref)

    manifest = {"symbols": {c: qc_series(prices[c], ref) for c in prices.columns}}
    if irx is not None:
        irx = irx[~irx.index.duplicated()].reindex(ref).ffill()
        manifest["cash"] = qc_series(irx.where(irx > 0), ref) | {"source": CASH_TICKER}
        # discount yield in percent -> simple daily return, lagged one session
        cash = (irx / 100.0 / 252.0).shift(1).fillna(0.0)
    else:
        manifest["cash"] = {"status": "MISSING", "note": "zero cash return used"}
        cash = pd.Series(0.0, index=ref)
    if any(v.get("status", "").startswith("FAIL") for v in manifest["symbols"].values()):
        raise SystemExit("dataset QC failure: " + json.dumps(manifest))
    manifest["calendar"] = {"first": str(ref[0].date()), "last": str(ref[-1].date()),
                            "sessions": int(len(ref))}
    return prices, cash, manifest


if __name__ == "__main__":
    _, _, m = build(*(sys.argv[1:3] if len(sys.argv) > 1 else []))
    print(json.dumps(m, indent=1))
