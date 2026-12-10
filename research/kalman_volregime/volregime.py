"""KALMAN v3: volatility forecasters incl. HMM-regime conditional. See PROTOCOL.md."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(__file__)
for p in ("kalman_trend_v1", "kalman_zoo", "kalman_regime"):
    sys.path.insert(0, os.path.join(HERE, "..", p))
import regime as R  # noqa: E402
import zoo  # noqa: E402
from strategy import backtest, kalman_slope_frame, metrics, month_end_dates  # noqa: E402

ASSETS = ["SPY", "QQQ", "TLT", "GLD", "IEF"]
CORE4 = ["SPY", "QQQ", "TLT", "GLD"]
H = 21
START = "2010-01-01"


def forecasts(prices, p2):
    """Dict name -> DataFrame of daily variance forecasts made at close t."""
    r = np.log(prices[ASSETS]).diff()
    sq = r ** 2
    F = {"RV63": r.rolling(63, min_periods=63).var(),
         "EWMA": sq.ewm(alpha=0.06, adjust=False, min_periods=63).mean(),
         "HAR": 0.2 * sq.rolling(5).mean() + 0.3 * sq.rolling(21).mean() + 0.5 * sq.rolling(63).mean()}
    state = R.hmm_state(p2)
    prev = state.shift(1)  # regime known at previous close labels today's return
    out = pd.DataFrame(np.nan, index=prices.index, columns=ASSETS)
    me = month_end_dates(prices.index)
    win = 2520
    for d in me:
        loc = prices.index.get_loc(d)
        if pd.isna(p2.loc[d]).any():
            continue
        lo = max(0, loc - win + 1)
        lab = prev.iloc[lo: loc + 1]
        x = sq.iloc[lo: loc + 1]
        row = {}
        for a in ASSETS:
            v = 0.0
            for s in (0, 1):
                m = x[a][(lab == s).to_numpy()].dropna()
                vs = m.mean() if len(m) >= 60 else F["RV63"].at[d, a]
                v += float(p2.loc[d, s]) * vs
            row[a] = v
        out.loc[d] = pd.Series(row)
    F["HMM"] = out
    return F, r


def forecast_test(F, r, prices):
    me = [d for d in month_end_dates(prices.index) if d >= pd.Timestamp(START)]
    res = {}
    for a in ASSETS:
        rows = []
        for d in me:
            loc = prices.index.get_loc(d)
            if loc + H >= len(prices):
                continue
            rv = float((r[a].iloc[loc + 1: loc + 1 + H] ** 2).mean())
            f = {k: float(v.at[d, a]) for k, v in F.items()}
            if rv <= 0 or any(not np.isfinite(x) or x <= 0 for x in f.values()):
                continue
            rows.append({k: rv / x - math.log(rv / x) - 1 for k, x in f.items()})
        L = pd.DataFrame(rows)
        base = L["RV63"]
        res[a] = {k: {"qlike": round(float(L[k].mean()), 4),
                      "dm_t_vs_rv63": (round(float((L[k] - base).mean() / (L[k] - base).std(ddof=1) * math.sqrt(len(L))), 2)
                                       if k != "RV63" else None)} for k in L.columns}
        res[a]["months"] = len(L)
    return res


def trend_book(prices, r, var_f, cols=CORE4, vt=0.10):
    slope = kalman_slope_frame(np.log(prices[cols]), 252)
    rows = {}
    for d in month_end_dates(prices.index):
        loc = prices.index.get_loc(d)
        if d < pd.Timestamp("2009-11-01") or loc < 252:
            continue
        held = [c for c in cols if slope.at[d, c] > 0 and np.isfinite(var_f.at[d, c]) and var_f.at[d, c] > 0]
        w = pd.Series(dtype=float)
        if held:
            sd = np.sqrt(var_f.loc[d, held] * 252)
            raw = (1 / sd) / (1 / sd).sum()
            corr = r[held].iloc[loc - 62: loc + 1].corr().to_numpy()
            cov = np.outer(sd, sd) * corr
            pv = float(np.sqrt(raw.to_numpy() @ cov @ raw.to_numpy()))
            w = raw * (min(1.0, vt / pv) if pv > 0 else 0)
        rows[d] = w
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0)


def spy_vt(prices, var_f, vt=0.10):
    rows = {}
    for d in month_end_dates(prices.index):
        if d < pd.Timestamp("2009-11-01") or not np.isfinite(var_f.at[d, "SPY"]):
            continue
        rows[d] = pd.Series({"SPY": min(1.0, vt / math.sqrt(var_f.at[d, "SPY"] * 252))})
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0)


def riskparity(prices, var_f, cols=CORE4):
    rows = {}
    for d in month_end_dates(prices.index):
        if d < pd.Timestamp("2009-11-01"):
            continue
        v = var_f.loc[d, cols]
        if v.notna().all() and (v > 0).all():
            iv = 1 / np.sqrt(v)
            rows[d] = iv / iv.sum()
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--out")
    a = ap.parse_args()
    prices, aux, cash = zoo.load(a.csv)
    p2 = R.hmm_filtered(prices, aux, 2, 2009, prices.index[-1].year)
    F, r = forecasts(prices, p2)
    rep = {"forecast_test": forecast_test(F, r, prices)}
    Z = zoo.strategies(prices, aux, cash)
    S = {}
    for k, v in F.items():
        vm = v.copy()
        if k != "HMM":
            vm = v
        else:  # HMM forecasts exist at month ends only
            vm = v.reindex(prices.index)
        t = trend_book(prices, r, vm)
        S[f"trend_{k}"] = t
        S[f"spyvt_{k}"] = spy_vt(prices, vm)
        S[f"blend_{k}"] = zoo.blend(prices, [(1 / 3, t), (1 / 3, Z["macro_combo"]), (1 / 3, riskparity(prices, vm))])
    S["B_spy"] = Z["static_spy"]
    periods = {"2010_2026": (START, None), "2010_2019": (START, "2019-12-31"), "2020_2026": ("2020-01-01", None)}
    table = []
    for k, dec in S.items():
        dec = dec.loc["2009-11-01":]
        row = {"strategy": k}
        for c in (10, 25):
            daily = backtest(prices, dec, c, cash)
            for p, (s, e) in periods.items():
                m = metrics(daily, s, e)
                row[f"{p}_{c}bp"] = {x: m[x] for x in ("cagr", "vol", "sharpe", "max_drawdown", "turnover_per_year")}
        table.append(row)
    rep["strategies"] = table
    t = {x["strategy"]: x for x in table}
    h, b = t["trend_HMM"], t["trend_RV63"]
    rep["criteria"] = {
        "forecast_spy_hmm_better_dm_t_le_-2": (rep["forecast_test"]["SPY"]["HMM"]["qlike"] < rep["forecast_test"]["SPY"]["RV63"]["qlike"]
                                               and rep["forecast_test"]["SPY"]["HMM"]["dm_t_vs_rv63"] <= -2),
        "trend_hmm_sharpe_higher_both_periods": all(h[f"{p}_10bp"]["sharpe"] > b[f"{p}_10bp"]["sharpe"] for p in ("2010_2019", "2020_2026")),
        "trend_hmm_mdd_within_1pp": h["2010_2026_10bp"]["max_drawdown"] >= b["2010_2026_10bp"]["max_drawdown"] - 0.01,
    }
    rep["criteria"]["PASS"] = all(rep["criteria"].values())
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_VOLREGIME_BEGIN"); print(text); print("KALMAN_VOLREGIME_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
