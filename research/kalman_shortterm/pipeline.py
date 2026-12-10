"""KALMAN Short-term v1 pipeline: features, purged walk-forward, weekly book.

Pure functions over a wide DataFrame of adjusted closes and an eligibility
mask (same shape, True when the name may be traded on that date).
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "kalman_trend_v1"))
from strategy import kalman_slope_frame  # noqa: E402

HOLD = 5
FEATURES = ["r5", "r21", "r63", "r126", "r252", "mom12_1", "vol21", "vol63",
            "dist_high", "kslope126", "kslope252"]


def week_end_sessions(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby(index.to_period("W-FRI")).max().to_numpy())


def raw_features(prices: pd.DataFrame) -> dict:
    lp = np.log(prices)
    r1 = lp.diff()
    f = {f"r{n}": lp - lp.shift(n) for n in (5, 21, 63, 126, 252)}
    f["mom12_1"] = f["r252"] - f["r21"]
    f["vol21"] = r1.rolling(21, min_periods=21).std()
    f["vol63"] = r1.rolling(63, min_periods=63).std()
    f["dist_high"] = lp - lp.rolling(252, min_periods=252).max()
    for P in (126, 252):
        f[f"kslope{P}"] = kalman_slope_frame(lp, P) / f["vol63"]
    return f


def build_panel(prices: pd.DataFrame, eligible: pd.DataFrame) -> pd.DataFrame:
    """Long panel at week-end decision dates with rank features and label."""
    feats = raw_features(prices)
    lp = np.log(prices)
    idx = prices.index
    dates = week_end_sessions(idx)
    pos = idx.get_indexer(dates)
    rows = []
    for d, p in zip(dates, pos):
        elig = eligible.iloc[p]
        names = elig.index[elig.fillna(False).to_numpy(bool)]
        vals = pd.DataFrame({k: v.iloc[p][names] for k, v in feats.items()})
        vals = vals.dropna()
        if len(vals) < 3:
            continue
        ranks = vals.rank(pct=True)
        out = ranks.add_prefix("rk_")
        out["date"] = d
        out["symbol"] = vals.index
        if p + 1 + HOLD < len(idx):
            fwd = lp.iloc[p + 1 + HOLD][vals.index] - lp.iloc[p + 1][vals.index]
            out["fwd"] = fwd.to_numpy()
            out["label_end"] = idx[p + 1 + HOLD]
        else:
            out["fwd"] = np.nan
            out["label_end"] = pd.NaT
        rows.append(out)
    panel = pd.concat(rows, ignore_index=True)
    panel["label"] = panel["fwd"] - panel.groupby("date")["fwd"].transform("mean")
    return panel


def fit_predict(panel: pd.DataFrame, test_years, train_from: str, seed: int = 0) -> pd.DataFrame:
    from sklearn.ensemble import HistGradientBoostingRegressor
    from sklearn.linear_model import Ridge
    from sklearn.preprocessing import StandardScaler

    X_cols = [f"rk_{c}" for c in FEATURES]
    out = []
    for y in test_years:
        start = pd.Timestamp(f"{y}-01-01")
        train = panel[(panel["date"] >= pd.Timestamp(train_from))
                      & (panel["label_end"] < start) & panel["label"].notna()]
        test = panel[panel["date"].dt.year == y].copy()
        if len(train) < 200 or test.empty:
            continue
        sc = StandardScaler().fit(train[X_cols])
        ridge = Ridge(alpha=10.0).fit(sc.transform(train[X_cols]), train["label"])
        hgb = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05,
                                            max_leaf_nodes=15, min_samples_leaf=200,
                                            random_state=seed).fit(train[X_cols], train["label"])
        test["ridge"] = ridge.predict(sc.transform(test[X_cols]))
        test["hgb"] = hgb.predict(test[X_cols])
        g = test.groupby("date")
        test["primary"] = (g["ridge"].rank(pct=True) + g["hgb"].rank(pct=True)) / 2
        test["mom12_1"] = test["rk_mom12_1"]
        test["reversal5"] = 1 - test["rk_r5"]
        test["train_rows"] = len(train)
        test["train_last_label_end"] = train["label_end"].max()
        out.append(test)
    return pd.concat(out, ignore_index=True)


def spearman(a: pd.Series, b: pd.Series) -> float:
    return float(a.rank().corr(b.rank()))


def evaluate(pred: pd.DataFrame, model: str, k: int, cost_bps: float) -> dict:
    """Weekly top-k equal weight vs equal-weight universe; realised labels."""
    weeks = []
    prev = pd.Series(dtype=float)
    for d, g in pred[pred["fwd"].notna()].groupby("date"):
        ic = spearman(g[model], g["fwd"])
        top = g.nlargest(min(k, len(g)), model)
        w = pd.Series(1.0 / len(top), index=top["symbol"].to_numpy())
        allw = w.index.union(prev.index)
        turnover = float((w.reindex(allw, fill_value=0) - prev.reindex(allw, fill_value=0)).abs().sum())
        strat = float(np.expm1(top["fwd"]).mean()) - turnover * cost_bps / 1e4
        bench = float(np.expm1(g["fwd"]).mean())
        weeks.append((d, ic, strat, bench, turnover))
        prev = w
    df = pd.DataFrame(weeks, columns=["date", "ic", "strat", "bench", "turnover"]).set_index("date")
    ex = df["strat"] - df["bench"]
    n = len(df)
    ann = 52.0
    ic_t = float(df["ic"].mean() / df["ic"].std(ddof=1) * math.sqrt(n)) if n > 2 else float("nan")

    def cagr(r):
        return float((1 + r).prod() ** (ann / n) - 1) if n else float("nan")

    def sharpe(r):
        return float(r.mean() / r.std(ddof=1) * math.sqrt(ann)) if r.std(ddof=1) > 0 else float("nan")

    eq = (1 + df["strat"]).cumprod()
    return {
        "weeks": n, "start": str(df.index[0].date()), "end": str(df.index[-1].date()),
        "mean_ic": round(float(df["ic"].mean()), 4), "ic_t": round(ic_t, 2),
        "strat_cagr": round(cagr(df["strat"]), 4), "bench_cagr": round(cagr(df["bench"]), 4),
        "excess_ann": round(float(ex.mean() * ann), 4),
        "excess_sharpe": round(sharpe(ex), 3),
        "strat_sharpe": round(sharpe(df["strat"]), 3), "bench_sharpe": round(sharpe(df["bench"]), 3),
        "strat_mdd": round(float((eq / eq.cummax() - 1).min()), 4),
        "turnover_per_week": round(float(df["turnover"].mean()), 3),
        "excess_by_year": {int(y): round(float(v), 4) for y, v in
                           ex.groupby(ex.index.year).mean().mul(ann).items()},
    }


def report(pred: pd.DataFrame, k: int) -> dict:
    res = {m: {f"{c}bp": evaluate(pred, m, k, c) for c in (10, 25)}
           for m in ("primary", "ridge", "hgb", "mom12_1", "reversal5")}
    p = res["primary"]["25bp"]
    res["criteria"] = {
        "ic_positive_t_ge_2": p["mean_ic"] > 0 and p["ic_t"] >= 2.0,
        "excess_positive_25bp": p["excess_ann"] > 0,
        "beats_momentum_25bp": p["excess_ann"] > res["mom12_1"]["25bp"]["excess_ann"],
    }
    res["criteria"]["PASS"] = all(res["criteria"].values())
    return res
