"""KALMAN Trend v1: causal Kalman trend + inverse-vol + vol-target ETF book.

Pure functions over a pandas DataFrame of adjusted daily closes (columns =
symbols, DatetimeIndex). No network, no broker, no writes. See PROTOCOL.md.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def hp_lambda(cutoff_period: float) -> float:
    """Smoothing ratio sigma_eps^2 / sigma_slope^2 for a given cutoff period."""
    w = 2.0 * math.pi / cutoff_period
    return 1.0 / (4.0 * (1.0 - math.cos(w)) ** 2)


def kalman_slope(log_price: pd.Series, cutoff_period: float = 252) -> pd.Series:
    """Filtered (one-sided) slope of a local linear trend model.

    State x = [level, slope]; level_t = level_{t-1} + slope_{t-1};
    slope_t = slope_{t-1} + zeta; y_t = level_t + eps. Level noise is zero.
    Only the ratio q = var(zeta)/var(eps) matters for the filtered state, so
    var(eps) = 1. Value at t uses observations up to and including t only.
    Missing observations are skipped (prediction only).
    """
    q = 1.0 / hp_lambda(cutoff_period)
    F = np.array([[1.0, 1.0], [0.0, 1.0]])
    Q = np.array([[0.0, 0.0], [0.0, q]])
    H = np.array([1.0, 0.0])
    y = log_price.to_numpy(dtype=float)
    out = np.full(len(y), np.nan)
    x = None
    P = None
    for t, obs in enumerate(y):
        if x is None:
            if np.isfinite(obs):
                x = np.array([obs, 0.0])
                P = np.diag([1.0, 1.0])
                out[t] = x[1]
            continue
        x = F @ x
        P = F @ P @ F.T + Q
        if np.isfinite(obs):
            s = H @ P @ H + 1.0
            k = (P @ H) / s
            x = x + k * (obs - H @ x)
            P = P - np.outer(k, H @ P)
            out[t] = x[1]
    return pd.Series(out, index=log_price.index, name=log_price.name)


def sma_signal(price: pd.Series, window: int = 210) -> pd.Series:
    """+1/0 classic SMA rule as a slope-like score (price minus SMA)."""
    return price - price.rolling(window, min_periods=window).mean()


@dataclass(frozen=True)
class Config:
    cutoff_period: float = 252
    vol_window: int = 63
    vol_target: float = 0.10
    gross_cap: float = 1.0
    cost_bps: float = 10.0
    warmup: int = 252
    signal: str = "kalman"  # or "sma"


def month_end_dates(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    s = pd.Series(index, index=index)
    return pd.DatetimeIndex(s.groupby(index.to_period("M")).max().to_numpy())


def target_weights(prices: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Target weights decided at each month-end close (rows = decision dates)."""
    logp = np.log(prices)
    rets = logp.diff()
    if cfg.signal == "kalman":
        score = logp.apply(lambda c: kalman_slope(c, cfg.cutoff_period))
    elif cfg.signal == "sma":
        score = prices.apply(sma_signal)
    else:
        raise ValueError(cfg.signal)
    decisions = month_end_dates(prices.index)
    rows = {}
    for d in decisions:
        loc = prices.index.get_loc(d)
        if loc < cfg.warmup:
            continue
        window = rets.iloc[loc - cfg.vol_window + 1: loc + 1]
        sc = score.loc[d]
        held = [c for c in prices.columns
                if np.isfinite(sc[c]) and sc[c] > 0
                and window[c].notna().all()]
        w = pd.Series(0.0, index=prices.columns)
        if held:
            vol = window[held].std(ddof=1)
            if (vol > 0).all():
                raw = (1.0 / vol) / (1.0 / vol).sum()
                cov = window[held].cov().to_numpy() * TRADING_DAYS
                port_vol = float(np.sqrt(raw.to_numpy() @ cov @ raw.to_numpy()))
                scale = min(cfg.gross_cap, cfg.vol_target / port_vol) if port_vol > 0 else 0.0
                w[held] = raw * scale
        rows[d] = w
    return pd.DataFrame(rows).T.sort_index()


def static_weights(prices: pd.DataFrame, weights: dict) -> pd.DataFrame:
    decisions = month_end_dates(prices.index)
    w = pd.Series(0.0, index=prices.columns)
    for k, v in weights.items():
        w[k] = v
    return pd.DataFrame([w] * len(decisions), index=decisions)


def backtest(prices: pd.DataFrame, decisions: pd.DataFrame, cost_bps: float) -> pd.DataFrame:
    """Daily simulation. Weights decided at close t are traded at close t+1.

    Between rebalances weights drift with prices. Cost = cost_bps per unit of
    one-way turnover, charged on the trade day. Cash earns zero.
    Returns DataFrame with columns ret, turnover, gross.
    """
    simple = prices.pct_change()
    idx = prices.index
    trade_on = {}
    for d, w in decisions.iterrows():
        loc = idx.get_loc(d)
        if loc + 1 < len(idx):
            trade_on[idx[loc + 1]] = w
    w = pd.Series(0.0, index=prices.columns)
    out = []
    started = False
    for t in idx:
        r = simple.loc[t].fillna(0.0)
        if started:
            port_r = float((w * r).sum())
            grown = w * (1.0 + r)
            total = 1.0 + port_r
            w = grown / total if total != 0 else grown
        else:
            port_r = 0.0
        turnover = 0.0
        if t in trade_on:
            new = trade_on[t]
            turnover = float((new - w).abs().sum())
            w = new.copy()
            started = True
        cost = turnover * cost_bps / 1e4
        net = (1.0 + port_r) * (1.0 - cost) - 1.0
        out.append((t, net, turnover, float(w.sum())))
    res = pd.DataFrame(out, columns=["date", "ret", "turnover", "gross"]).set_index("date")
    first = min(trade_on) if trade_on else idx[-1]
    return res.loc[first:]


def metrics(daily: pd.DataFrame, start: str, end: str | None = None) -> dict:
    d = daily.loc[start:end] if end else daily.loc[start:]
    r = d["ret"]
    if len(r) < 2:
        return {}
    eq = (1.0 + r).cumprod()
    years = len(r) / TRADING_DAYS
    cagr = float(eq.iloc[-1] ** (1.0 / years) - 1.0)
    vol = float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))
    sharpe = float(r.mean() / r.std(ddof=1) * math.sqrt(TRADING_DAYS)) if r.std() > 0 else float("nan")
    dd = eq / eq.cummax() - 1.0
    mdd = float(dd.min())
    return {
        "start": str(d.index[0].date()),
        "end": str(d.index[-1].date()),
        "cagr": round(cagr, 4),
        "vol": round(vol, 4),
        "sharpe": round(sharpe, 3),
        "max_drawdown": round(mdd, 4),
        "calmar": round(cagr / abs(mdd), 3) if mdd < 0 else None,
        "turnover_per_year": round(float(d["turnover"].sum() / years), 2),
        "avg_gross": round(float(d["gross"].mean()), 3),
        "total_return": round(float(eq.iloc[-1] - 1.0), 4),
    }
