"""Run KALMAN Short-term v1 experiments A (sector ETFs) and B (PIT stocks).

Usage: python run.py --exp A|B [--csv prices.csv] [--out report.json]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

import numpy as np
import pandas as pd

from pipeline import build_panel, fit_predict, report

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "kalman_universe"))

SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
B_SUSPECTS_NOTE = "re-entry and late-price-start tickers excluded"


def yf_close(symbols, start):
    import yfinance as yf
    px = yf.download(symbols, start=start, auto_adjust=True, progress=False, threads=True)["Close"]
    return px.sort_index().dropna(how="all")


def fingerprint(df):
    return {"rows": len(df), "cols": int(df.shape[1]), "first": str(df.index[0].date()),
            "last": str(df.index[-1].date()),
            "sha256": hashlib.sha256(df.round(6).to_csv().encode()).hexdigest()}


def exp_a(csv=None):
    px = pd.read_csv(csv, index_col=0, parse_dates=True) if csv else yf_close(SECTORS, "2000-01-01")
    px = px[[c for c in SECTORS if c in px.columns]]
    elig = px.notna() & (px.notna().cumsum() >= 252)
    panel = build_panel(px, elig)
    last = px.index[-1].year
    pred = fit_predict(panel, range(2010, last + 1), "2001-01-01")
    return {"experiment": "A_sector_etfs", "data": fingerprint(px), "k": 3,
            **report(pred, 3), "train_rows_by_year": _train_rows(pred)}


def exp_b(csv=None):
    import universe as u
    raw = u.fetch(u.HIST_URL)
    membership = u.load_membership(raw)
    suspects = set(u.reuse_suspects(membership))
    ever = sorted(set().union(*membership.loc["2014-01-01":]))
    if csv:
        px = pd.read_csv(csv, index_col=0, parse_dates=True)
    else:
        px = yf_close([u.yahoo_symbol(t) for t in ever], "2014-01-01")
    px.columns = [c.replace("-", ".") for c in px.columns]
    px = px.loc[:"2026-09-30"]
    # late price start relative to first membership => likely reused symbol
    first_member = {}
    for d, mem in membership.loc["2014-01-01":].items():
        for t in mem:
            first_member.setdefault(t, d)
    late = {t for t in px.columns if px[t].first_valid_index() is not None
            and px[t].first_valid_index() > max(first_member.get(t, px.index[0]), px.index[0]) + pd.Timedelta(days=40)}
    excluded = suspects | late
    pos = membership.index.searchsorted(px.index, side="right") - 1
    mem_rows = [membership.iloc[p] if p >= 0 else frozenset() for p in pos]
    cols = [c for c in px.columns if c not in excluded]
    px = px[cols]
    elig = pd.DataFrame([[c in m for c in cols] for m in mem_rows], index=px.index, columns=cols)
    elig &= px.notna() & (px.notna().cumsum() >= 252)
    panel = build_panel(px, elig)
    panel = panel[panel["date"] <= pd.Timestamp("2026-08-31")]
    pred = fit_predict(panel, range(2019, 2027), "2015-01-01")
    return {"experiment": "B_pit_sp500_stocks", "data": fingerprint(px), "k": 50,
            "excluded_tickers": len(excluded), "membership_sha256": hashlib.sha256(raw).hexdigest(),
            "note": B_SUSPECTS_NOTE, "avg_eligible_per_week": round(float(panel.groupby("date").size().mean()), 1),
            **report(pred, 50), "train_rows_by_year": _train_rows(pred)}


def _train_rows(pred):
    return {int(y): int(v) for y, v in pred.groupby(pred["date"].dt.year)["train_rows"].first().items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", choices=["A", "B"], required=True)
    ap.add_argument("--csv")
    ap.add_argument("--out")
    a = ap.parse_args()
    rep = exp_a(a.csv) if a.exp == "A" else exp_b(a.csv)
    text = json.dumps(rep, indent=1, default=str)
    print(f"KALMAN_SHORT_{a.exp}_BEGIN")
    print(text)
    print(f"KALMAN_SHORT_{a.exp}_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
