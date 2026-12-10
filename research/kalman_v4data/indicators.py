"""RSI and MACD with fixed, pre-registered parameters (no tuning).

RSI(14): Wilder smoothing (alpha = 1/14), seeded with the simple mean of the
first 14 changes. MACD(12, 26, 9): EMA12 - EMA26 of close, signal = EMA9 of
MACD, histogram = MACD - signal; EMAs use adjust=False. Both are causal: the
value at t uses closes up to and including t only.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

RSI_N = 14
MACD_FAST, MACD_SLOW, MACD_SIG = 12, 26, 9


def rsi(close: pd.Series, n: int = RSI_N) -> pd.Series:
    c = close.astype(float)
    d = c.diff()
    up, dn = d.clip(lower=0), (-d).clip(lower=0)
    out = pd.Series(np.nan, index=c.index)
    vals_u, vals_d = up.values, dn.values
    valid = np.where(~np.isnan(d.values))[0]
    if len(valid) < n:
        return out
    s = valid[0]
    au, ad = np.mean(vals_u[s:s + n]), np.mean(vals_d[s:s + n])
    res = np.full(len(c), np.nan)
    def val(au, ad):
        return 100.0 if ad == 0 else 100 - 100 / (1 + au / ad)
    res[s + n - 1] = val(au, ad)
    for i in range(s + n, len(c)):
        u, w = vals_u[i], vals_d[i]
        if np.isnan(u):
            continue
        au = (au * (n - 1) + u) / n
        ad = (ad * (n - 1) + w) / n
        res[i] = val(au, ad)
    return pd.Series(res, index=c.index)


def macd(close: pd.Series, fast: int = MACD_FAST, slow: int = MACD_SLOW, sig: int = MACD_SIG) -> pd.DataFrame:
    c = close.astype(float)
    m = c.ewm(span=fast, adjust=False).mean() - c.ewm(span=slow, adjust=False).mean()
    s = m.ewm(span=sig, adjust=False).mean()
    out = pd.DataFrame({"macd": m, "signal": s, "hist": m - s})
    out.iloc[: slow - 1] = np.nan  # warm-up
    return out
