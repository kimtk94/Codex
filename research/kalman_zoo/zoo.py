"""KALMAN strategy zoo: many fixed, low-turnover strategies on free data.

Every strategy is a function returning month-end (or daily, for seasonality)
target weights computed only from data up to each decision date. All are run
through the same backtest (trade at next close, cost on turnover, uninvested
weight earns the T-bill). See PROTOCOL.md. Research only; no live access.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "kalman_trend_v1"))
from strategy import Config, backtest, kalman_slope_frame, metrics, month_end_dates, target_weights  # noqa: E402

ETFS = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "IEF", "SHY", "AGG", "LQD", "HYG", "GLD", "DBC", "VNQ"]
SECTORS = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
AUX = ["^IRX", "^TNX", "^VIX"]
CORE4 = ["SPY", "QQQ", "TLT", "GLD"]
EXT13 = ["SPY", "QQQ", "TLT", "GLD", "IWM", "EFA", "EEM", "IEF", "SHY", "LQD", "HYG", "DBC", "VNQ"]
START = "2010-01-01"


# ---------------------------------------------------------------- data
def load(csv=None):
    if csv:
        df = pd.read_csv(csv, index_col=0, parse_dates=True)
    else:
        import yfinance as yf
        want = ETFS + SECTORS + AUX
        df = yf.download(want, start="2000-01-01", auto_adjust=True,
                         progress=False, threads=False)["Close"]
        missing = [c for c in want if c not in df.columns or df[c].notna().sum() == 0]
        if missing:  # one retry for transient vendor/cache failures
            extra = yf.download(missing, start="2000-01-01", auto_adjust=True,
                                progress=False, threads=False)["Close"]
            if isinstance(extra, pd.Series):
                extra = extra.to_frame(missing[0])
            for c in extra.columns:
                df[c] = extra[c]
    df = df.sort_index()
    df = df[~df.index.duplicated()]
    missing = [c for c in ETFS + SECTORS + AUX if c not in df.columns or df[c].notna().sum() == 0]
    if missing:
        raise SystemExit(f"fail-closed: no data for {missing}")
    ref = df["SPY"].dropna().index
    df = df.reindex(ref)
    prices = df[[c for c in ETFS + SECTORS if c in df.columns]]
    aux = df[[c for c in AUX if c in df.columns]].ffill()
    cash = (aux["^IRX"] / 100 / 252).shift(1).fillna(0.0)
    return prices, aux, cash


# ------------------------------------------------------------- helpers
def frame(prices, rows):
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0).sort_index()


def mends(prices):
    return [d for d in month_end_dates(prices.index) if prices.index.get_loc(d) >= 260]


def static(prices, w):
    return frame(prices, {d: pd.Series(w) for d in mends(prices)})


def ret_n(prices, n, skip=0):
    lp = np.log(prices)
    return lp.shift(skip) - lp.shift(n)


def ok(prices, d, cols, hist=252):
    loc = prices.index.get_loc(d)
    h = prices.iloc[: loc + 1][cols].notna().sum()
    return [c for c in cols if h[c] >= hist and pd.notna(prices.at[d, c])]


def inv_vol(prices, cols, vol_window=63):
    r = np.log(prices[cols]).diff()
    vol = r.rolling(vol_window, min_periods=vol_window).std()
    rows = {}
    for d in mends(prices):
        c = [x for x in ok(prices, d, cols) if pd.notna(vol.at[d, x]) and vol.at[d, x] > 0]
        if c:
            iv = 1 / vol.loc[d, c]
            rows[d] = iv / iv.sum()
    return frame(prices, rows)


def vol_target_spy(prices, target=0.10):
    r = np.log(prices["SPY"]).diff()
    vol = r.rolling(63, min_periods=63).std() * math.sqrt(252)
    return frame(prices, {d: pd.Series({"SPY": min(1.0, target / vol.at[d])}) for d in mends(prices)})


def trend_switch(prices, rule, risk="SPY", safe="IEF"):
    """Hold `risk` when its trend is up, else `safe` (None = T-bill)."""
    p = prices[risk]
    if rule == "sma210":
        sig = p - p.rolling(210, min_periods=210).mean()
    else:
        sig = kalman_slope_frame(np.log(prices[[risk]]), int(rule[6:]))[risk]
    rows = {}
    for d in mends(prices):
        rows[d] = pd.Series({risk: 1.0}) if sig.at[d] > 0 else (pd.Series({safe: 1.0}) if safe else pd.Series(dtype=float))
    return frame(prices, rows)


def dual_momentum(prices, cash, lookback=252):
    """Antonacci-style GEM: SPY vs EFA relative, absolute vs T-bill, else AGG."""
    r = ret_n(prices, lookback)
    tb = np.log1p(cash).rolling(lookback, min_periods=lookback).sum()
    rows = {}
    for d in mends(prices):
        if r.at[d, "SPY"] > tb.at[d]:
            rows[d] = pd.Series({"SPY" if r.at[d, "SPY"] >= r.at[d, "EFA"] else "EFA": 1.0})
        else:
            rows[d] = pd.Series({"AGG": 1.0})
    return frame(prices, rows)


def sector_rotation(prices, n=3, lookback=252, skip=21, filt=False):
    r = ret_n(prices, lookback, skip)
    spy_sma = prices["SPY"] - prices["SPY"].rolling(210, min_periods=210).mean()
    rows = {}
    for d in mends(prices):
        if filt and spy_sma.at[d] <= 0:
            rows[d] = pd.Series({"IEF": 1.0})
            continue
        c = [x for x in ok(prices, d, SECTORS) if pd.notna(r.at[d, x])]
        top = r.loc[d, c].nlargest(n).index
        rows[d] = pd.Series(1.0 / len(top), index=top)
    return frame(prices, rows)


def macro_regime(prices, aux, which):
    """Market-priced macro signals (never revised): curve, credit, VIX."""
    curve = aux["^TNX"] - aux["^IRX"]
    ratio = np.log(prices["HYG"]) - np.log(prices["IEF"])
    credit = ratio - ratio.rolling(200, min_periods=200).mean()
    vix = aux["^VIX"]
    vix_sig = vix.rolling(20).mean() - vix.rolling(252, min_periods=252).mean()
    rows = {}
    for d in mends(prices):
        sig = {"curve": curve.at[d] > 0,
               "credit": (credit.at[d] > 0) if pd.notna(credit.at[d]) else True,
               "vix": (vix_sig.at[d] < 0) if pd.notna(vix_sig.at[d]) else True}
        if which == "combo":
            s = sum(sig.values()) / 3
            rows[d] = pd.Series({"SPY": s, "IEF": 1 - s})
        else:
            rows[d] = pd.Series({"SPY": 1.0} if sig[which] else {"IEF": 1.0})
    return frame(prices, rows)


def turn_of_month(prices):
    """Hold SPY over the last session and first three sessions of each month.

    Return on the last session L needs the position from close L-1, so the
    decision is at L-2 (trade next close). Exit after F3: decide at F2.
    """
    idx = prices.index
    rows = {}
    for d in month_end_dates(idx):
        l = idx.get_loc(d)
        if l - 2 >= 0 and l + 2 < len(idx):
            rows[idx[l - 2]] = pd.Series({"SPY": 1.0})
            rows[idx[l + 2]] = pd.Series(dtype=float)
    return frame(prices, rows)


def sell_in_may(prices):
    rows = {}
    for d in mends(prices):
        nxt = (d + pd.offsets.MonthBegin(1)).month
        rows[d] = pd.Series({"SPY": 1.0} if nxt in (11, 12, 1, 2, 3, 4) else {"IEF": 1.0})
    return frame(prices, rows)


def blend(prices, parts):
    """Weighted mix of other strategies' month-end weights."""
    idx = sorted(set().union(*[set(p.index) for _, p in parts]))
    out = sum(w * p.reindex(idx).ffill().fillna(0.0) for w, p in parts)
    return out.reindex(columns=prices.columns).fillna(0.0)


def trend_book(prices, cols, P=252, signal="kalman", vt=0.10):
    sub = prices[cols]
    dec = target_weights(sub, Config(signal=signal, cutoff_period=P, vol_target=vt))
    return dec.reindex(columns=prices.columns).fillna(0.0)


def strategies(prices, aux, cash):
    S = {}
    S["static_spy"] = static(prices, {"SPY": 1})
    S["static_60_40_tlt"] = static(prices, {"SPY": .6, "TLT": .4})
    S["static_60_40_ief"] = static(prices, {"SPY": .6, "IEF": .4})
    S["static_ew_core4"] = static(prices, {c: .25 for c in CORE4})
    S["static_permanent"] = static(prices, {"SPY": .25, "TLT": .25, "GLD": .25, "SHY": .25})
    S["static_allweather"] = static(prices, {"SPY": .3, "TLT": .4, "IEF": .15, "GLD": .075, "DBC": .075})
    S["riskparity_core4"] = inv_vol(prices, CORE4)
    S["riskparity_ext13"] = inv_vol(prices, EXT13)
    S["voltarget_spy_10"] = vol_target_spy(prices, .10)
    S["voltarget_spy_15"] = vol_target_spy(prices, .15)
    for P in (126, 252, 504):
        S[f"trend_kalman{P}_core4"] = trend_book(prices, CORE4, P)
        S[f"trend_kalman{P}_ext13"] = trend_book(prices, EXT13, P)
    S["trend_sma210_core4"] = trend_book(prices, CORE4, signal="sma")
    S["trend_sma210_ext13"] = trend_book(prices, EXT13, signal="sma")
    S["trend_kalman252_core4_vt12"] = trend_book(prices, CORE4, 252, vt=.12)
    S["switch_spy_sma210_ief"] = trend_switch(prices, "sma210")
    S["switch_spy_kalman252_ief"] = trend_switch(prices, "kalman252")
    S["switch_spy_sma210_cash"] = trend_switch(prices, "sma210", safe=None)
    S["switch_qqq_kalman252_ief"] = trend_switch(prices, "kalman252", risk="QQQ")
    S["dualmom_gem_12m"] = dual_momentum(prices, cash, 252)
    S["dualmom_gem_6m"] = dual_momentum(prices, cash, 126)
    S["sector_top3_12_1"] = sector_rotation(prices)
    S["sector_top3_6m"] = sector_rotation(prices, lookback=126, skip=0)
    S["sector_top3_12_1_filter"] = sector_rotation(prices, filt=True)
    S["sector_top5_12_1"] = sector_rotation(prices, n=5)
    for m in ("curve", "credit", "vix", "combo"):
        S[f"macro_{m}"] = macro_regime(prices, aux, m)
    S["season_sell_in_may"] = sell_in_may(prices)
    S["season_turn_of_month"] = turn_of_month(prices)
    S["combo_trend_plus_sectors"] = blend(prices, [(.5, S["trend_kalman252_core4"]),
                                                   (.5, S["sector_top3_12_1_filter"])])
    S["combo_trend_plus_dualmom"] = blend(prices, [(.5, S["trend_kalman252_core4"]),
                                                   (.5, S["dualmom_gem_12m"])])
    S["combo_trend_macro_riskparity"] = blend(prices, [(1/3, S["trend_kalman252_core4"]),
                                                       (1/3, S["macro_combo"]),
                                                       (1/3, S["riskparity_core4"])])
    return S


# -------------------------------------------------------- statistics
def monthly(daily):
    return (1 + daily["ret"]).groupby(daily.index.to_period("M")).prod() - 1


def reality_check(excess: pd.DataFrame, block=6, draws=5000, seed=0):
    """White-style reality check on mean monthly excess (studentised max).

    Returns p-value of the best strategy under the null that no strategy has
    positive expected excess, using centred circular block bootstrap.
    """
    rng = np.random.default_rng(seed)
    X = excess.to_numpy()
    T, K = X.shape
    mu = X.mean(0)
    sd = X.std(0, ddof=1)
    sd[sd == 0] = np.inf
    stat = np.max(np.sqrt(T) * mu / sd)
    centred = X - mu
    nb = int(np.ceil(T / block))
    exceed = 0
    for _ in range(draws):
        starts = rng.integers(0, T, nb)
        ix = (starts[:, None] + np.arange(block)[None, :]).ravel()[:T] % T
        b = centred[ix]
        if np.max(np.sqrt(T) * b.mean(0) / sd) >= stat:
            exceed += 1
    return float((exceed + 1) / (draws + 1)), float(stat)


def deflated_sharpe(r: pd.Series, sr_trials: np.ndarray, n_trials: int) -> float:
    """Bailey & Lopez de Prado DSR (per-period Sharpe, monthly data)."""
    from statistics import NormalDist
    nd = NormalDist()
    T = len(r)
    sr = r.mean() / r.std(ddof=1)
    g3 = float(((r - r.mean()) ** 3).mean() / r.std(ddof=0) ** 3)
    g4 = float(((r - r.mean()) ** 4).mean() / r.std(ddof=0) ** 4)
    v = np.var(sr_trials, ddof=1)
    e = 0.5772156649
    sr0 = math.sqrt(v) * ((1 - e) * nd.inv_cdf(1 - 1 / n_trials) + e * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    z = (sr - sr0) * math.sqrt(T - 1) / math.sqrt(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2)
    return float(nd.cdf(z))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--out")
    a = ap.parse_args()
    prices, aux, cash = load(a.csv)
    S = strategies(prices, aux, cash)
    periods = {"2010_2026": (START, None), "2010_2019": (START, "2019-12-31"),
               "2020_2026": ("2020-01-01", None)}
    rows, mret = {}, {}
    for name, dec in S.items():
        dec = dec.loc[pd.Timestamp(START) - pd.Timedelta(days=40):]
        res = {}
        for c in (10, 25):
            daily = backtest(prices, dec, c, cash)
            res[f"{c}bp"] = {k: metrics(daily, s, e) for k, (s, e) in periods.items()}
            if c == 10:
                mret[name] = monthly(daily.loc[START:])
        rows[name] = res
    M = pd.DataFrame(mret).dropna()
    M = M.iloc[1:-1]  # drop partial first/last months
    ex_spy = M.sub(M["static_spy"], axis=0).drop(columns=["static_spy"])
    p_rc, stat = reality_check(ex_spy)
    # risk-adjusted version: scale each strategy to SPY's full-sample vol
    scaled = M.mul(M["static_spy"].std() / M.std(), axis=1)
    p_rc_sr, stat_sr = reality_check(scaled.sub(scaled["static_spy"], axis=0).drop(columns=["static_spy"]))
    msr = (M.mean() / M.std(ddof=1)).to_numpy()
    dsr = {k: round(deflated_sharpe(M[k], msr, M.shape[1]), 3) for k in M.columns}
    corr = M.corr().round(2)
    spy = rows["static_spy"]["10bp"]["2010_2026"]
    table = []
    for k, v in rows.items():
        f = v["10bp"]["2010_2026"]
        f25 = v["25bp"]["2010_2026"]
        table.append({"strategy": k, "cagr": f["cagr"], "vol": f["vol"], "sharpe": f["sharpe"],
                      "mdd": f["max_drawdown"], "calmar": f["calmar"], "turnover": f["turnover_per_year"],
                      "sharpe_25bp": f25["sharpe"], "cagr_25bp": f25["cagr"],
                      "sharpe_2010_19": v["10bp"]["2010_2019"]["sharpe"],
                      "sharpe_2020_26": v["10bp"]["2020_2026"]["sharpe"],
                      "mdd_2020_26": v["10bp"]["2020_2026"]["max_drawdown"],
                      "dsr": dsr.get(k),
                      "v1_criteria_pass": bool(f["sharpe"] > spy["sharpe"]
                                               and abs(f["max_drawdown"]) <= .6 * abs(spy["max_drawdown"])
                                               and f["cagr"] >= spy["cagr"] - .04
                                               and f25["sharpe"] > spy["sharpe"]
                                               and abs(f25["max_drawdown"]) <= .6 * abs(spy["max_drawdown"]))})
    table.sort(key=lambda r: -r["sharpe"])
    rep = {"data": {"rows": len(prices), "last": str(prices.index[-1].date()),
                    "sha256": hashlib.sha256(prices.round(6).to_csv().encode()).hexdigest(),
                    "first_valid": {c: str(prices[c].first_valid_index().date()) for c in prices.columns
                                    if prices[c].first_valid_index() is not None}},
           "n_strategies": len(S), "months": len(M),
           "reality_check_vs_spy": {"p_value_best": round(p_rc, 4), "max_t": round(stat, 2)},
           "reality_check_vol_matched_vs_spy": {"p_value_best": round(p_rc_sr, 4), "max_t": round(stat_sr, 2)},
           "table": table, "correlation_monthly": corr.to_dict()}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_ZOO_BEGIN"); print(text); print("KALMAN_ZOO_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
