"""Monthly paper-weight table for the frozen candidate (KALMAN robust BASE). Research only.

Produces target weights for recent complete month-ends plus a preview at the latest close.
No orders, no broker, no live systems. Fails closed on stale or incomplete data.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("kalman_robust", "kalman_zoo", "kalman_trend_v1"):
    sys.path.insert(0, os.path.join(HERE, "..", sub))
import robust as RB  # noqa: E402
import zoo as Z  # noqa: E402
from strategy import month_end_dates  # noqa: E402

ASSETS = ["SPY", "QQQ", "TLT", "IEF", "GLD"]
NEEDED = ASSETS + ["HYG"]
MAX_STALE_BDAYS = 5
MAX_ABS_DAILY_MOVE = 0.25
NO_MACRO = (0.5, 0.0, 0.5)   # informational only; the frozen candidate is BASE["wts"]


class DataGateError(RuntimeError):
    pass


def complete_month_ends(idx: pd.DatetimeIndex):
    me = list(month_end_dates(idx))
    last = idx[-1]
    if (last + pd.offsets.BDay(1)).month == last.month:   # current month not finished
        me = me[:-1]
    return pd.DatetimeIndex(me)


def gate(prices, aux, asof: pd.Timestamp, today: pd.Timestamp | None = None):
    """Raise DataGateError when inputs are not fit for a weight decision at `asof`."""
    issues = []
    last = prices.index[-1]
    if today is not None and len(pd.bdate_range(last, today)) - 1 > MAX_STALE_BDAYS:
        issues.append(f"stale data: last close {last.date()} vs today {today.date()}")
    for c in NEEDED:
        if c not in prices or pd.isna(prices.at[asof, c]):
            issues.append(f"missing price {c} at {asof.date()}")
    for c in ("^IRX", "^TNX", "^VIX"):
        if c not in aux or pd.isna(aux.at[asof, c]):
            issues.append(f"missing {c} at {asof.date()}")
    win = prices.loc[:asof, NEEDED].iloc[-260:]
    mv = win.pct_change().abs().max()
    for c, v in mv.items():
        if v > MAX_ABS_DAILY_MOVE:
            issues.append(f"suspicious daily move {c} {v:.1%} in last 260 sessions")
    if issues:
        raise DataGateError("; ".join(issues))


def weights_at(prices, aux, dates, wts):
    comps = RB.components(prices, aux, RB.BASE, dates)
    _, sig = RB.macro_w(prices, aux, RB.BASE["credit_ma"], RB.BASE["vix"], dates, detail=True)
    tot = RB.blend(prices, comps, wts).reindex(columns=ASSETS).fillna(0.0)
    tot["CASH"] = 1 - tot.sum(axis=1)
    return tot, comps, sig


def build(prices, aux, months=24, today=None):
    idx = prices.index
    me = complete_month_ends(idx)
    hist_dates = me[-months:]
    gate(prices, aux, hist_dates[-1], today)
    tot, comps, sig = weights_at(prices, aux, hist_dates, RB.BASE["wts"])
    alt, _, _ = weights_at(prices, aux, hist_dates, NO_MACRO)
    turnover = tot[ASSETS].diff().abs().sum(axis=1)
    d = hist_dates[-1]
    nxt = idx[idx.get_loc(d) + 1] if idx.get_loc(d) + 1 < len(idx) else None
    prev_tot, _, _ = weights_at(prices, aux, pd.DatetimeIndex([idx[-1]]), RB.BASE["wts"])
    for w in (tot, alt, prev_tot):
        if (w[ASSETS] < -1e-9).any().any() or (w["CASH"] < -1e-6).any():
            raise DataGateError("weights out of bounds (negative or levered)")
    return {
        "generated_for_last_close": str(idx[-1].date()),
        "decision": {"date": str(d.date()),
                     "trade_at_close_of": str(nxt.date()) if nxt is not None else "next session",
                     "weights": {k: round(float(v), 4) for k, v in tot.loc[d].items()},
                     "components": {k: {c: round(float(x), 4) for c, x in v.loc[d].items() if abs(x) > 1e-9}
                                    for k, v in comps.items()},
                     "macro_signals": sig[d],
                     "turnover_vs_prior_month": round(float(turnover.loc[d]), 4)},
        "preview_latest_close": {"date": str(idx[-1].date()),
                                 "weights": {k: round(float(v), 4) for k, v in prev_tot.iloc[0].items()}},
        "history": {str(t.date()): {k: round(float(v), 4) for k, v in r.items()} for t, r in tot.iterrows()},
        "history_turnover": {str(t.date()): round(float(v), 4) for t, v in turnover.dropna().items()},
        "no_macro_informational": {str(t.date()): {k: round(float(v), 4) for k, v in r.items()}
                                   for t, r in alt.tail(3).iterrows()},
    }


def to_markdown(rep) -> str:
    dec = rep["decision"]
    cols = ASSETS + ["CASH"]
    L = ["# KALMAN candidate — paper weights (research only, no orders)", "",
         f"Data through {rep['generated_for_last_close']}. Candidate = 1/3 trend (Kalman-252, 10% vol) "
         "+ 1/3 macro vote + 1/3 inverse-vol risk parity. Decided at month-end close, traded next close.", "",
         f"## Current decision: {dec['date']} (trade at close of {dec['trade_at_close_of']})", "",
         "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols),
         "| " + " | ".join(f"{dec['weights'][c]:.1%}" for c in cols) + " |", "",
         "Macro signals: " + ", ".join(f"{k} {'risk-on' if v else 'risk-off'}" for k, v in dec["macro_signals"].items()),
         f"Turnover vs prior month: {dec['turnover_vs_prior_month']:.1%}", "",
         "Components (each is 1/3 of the book):", ""]
    for k, v in dec["components"].items():
        L.append(f"- {k}: " + (", ".join(f"{c} {x:.1%}" for c, x in v.items()) or "all cash"))
    p = rep["preview_latest_close"]
    L += ["", f"## Preview if decided at latest close {p['date']} (not a decision)", "",
          "| " + " | ".join(cols) + " |", "|" + "---|" * len(cols),
          "| " + " | ".join(f"{p['weights'][c]:.1%}" for c in cols) + " |", "",
          "## History (month-end decisions)", "", "| Date | " + " | ".join(cols) + " | Turnover |",
          "|---|" + "---|" * (len(cols) + 1)]
    for t, w in reversed(list(rep["history"].items())):
        to = rep["history_turnover"].get(t)
        L.append(f"| {t} | " + " | ".join(f"{w[c]:.1%}" for c in cols) + f" | {'' if to is None else f'{to:.1%}'} |")
    L += ["", "Informational only: the same book without the macro leg (1/2 trend + 1/2 risk parity), last 3 months.", "",
          "| Date | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for t, w in rep["no_macro_informational"].items():
        L.append(f"| {t} | " + " | ".join(f"{w[c]:.1%}" for c in cols) + " |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--md")
    ap.add_argument("--months", type=int, default=24)
    a = ap.parse_args(argv)
    prices, aux, _ = Z.load()
    try:
        rep = build(prices, aux, a.months, today=pd.Timestamp.today().normalize())
    except DataGateError as e:
        print(f"FAIL-CLOSED: {e}")
        raise SystemExit(2)
    md = to_markdown(rep)
    print("KALMAN_PAPER_BEGIN"); print(md); print("KALMAN_PAPER_END")
    if a.json:
        open(a.json, "w").write(json.dumps(rep, indent=1))
    if a.md:
        open(a.md, "w").write(md)


if __name__ == "__main__":
    main()
