"""Point-in-time clusters, regimes and regime-aware allocation. See PROTOCOL.md."""
from __future__ import annotations

import math
import os
import sys

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, leaves_list, linkage
from scipy.spatial.distance import squareform

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "kalman_trend_v1"))
sys.path.insert(0, os.path.join(HERE, "..", "kalman_zoo"))
from strategy import kalman_slope_frame, month_end_dates  # noqa: E402

UNIVERSE = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "IEF", "LQD", "HYG", "GLD", "DBC", "VNQ",
            "XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB", "XLRE", "XLC"]
MIN_HIST = 504
CORR_WIN = 756
CUT = 0.5
VT = 0.10


# ------------------------------------------------------------ clusters
def eligible(prices, loc):
    h = prices.iloc[: loc + 1].notna().sum()
    return [c for c in prices.columns if h[c] >= MIN_HIST and pd.notna(prices.iat[loc, prices.columns.get_loc(c)])]


def clusters_at(rets, loc, names):
    win = rets.iloc[max(0, loc - CORR_WIN + 1): loc + 1][names]
    win = win.loc[:, win.notna().sum() >= 252]
    names = list(win.columns)
    if len(names) < 2:
        return {n: i for i, n in enumerate(names)}, names
    corr = win.corr().fillna(0).clip(-1, 1)
    dist = np.sqrt((1 - corr.to_numpy()) / 2)
    np.fill_diagonal(dist, 0)
    Z = linkage(squareform(dist, checks=False), "average")
    lab = fcluster(Z, CUT, criterion="distance")
    return dict(zip(names, lab)), names


def hrp(cov: pd.DataFrame) -> pd.Series:
    """Lopez de Prado hierarchical risk parity."""
    names = list(cov.index)
    if len(names) == 1:
        return pd.Series(1.0, index=names)
    sd = np.sqrt(np.diag(cov))
    corr = cov / np.outer(sd, sd)
    dist = np.sqrt(np.clip((1 - corr.to_numpy()) / 2, 0, None))
    np.fill_diagonal(dist, 0)
    order = [names[i] for i in leaves_list(linkage(squareform(dist, checks=False), "single"))]
    w = pd.Series(1.0, index=order)
    items = [order]
    while items:
        items = [i[j:k] for i in items for j, k in ((0, len(i) // 2), (len(i) // 2, len(i))) if len(i) > 1]
        for a in range(0, len(items), 2):
            l, r = items[a], items[a + 1]

            def cvar(c):
                sub = cov.loc[c, c]
                iv = 1 / np.diag(sub)
                iv /= iv.sum()
                return float(iv @ sub.to_numpy() @ iv)
            vl, vr = cvar(l), cvar(r)
            alpha = 1 - vl / (vl + vr)
            w[l] *= alpha
            w[r] *= 1 - alpha
    return w.reindex(names)


def vol_scale(w, cov):
    if w.empty:
        return w
    v = float(np.sqrt(w.to_numpy() @ (cov.loc[w.index, w.index].to_numpy() * 252) @ w.to_numpy()))
    return w * (min(1.0, VT / v) if v > 0 else 0.0)


# ------------------------------------------------------------- regimes
def rule_regime(prices, aux):
    slope = kalman_slope_frame(np.log(prices[["SPY"]]), 252)["SPY"]
    vix = aux["^VIX"]
    stress = vix.rolling(20).mean() > vix.rolling(252, min_periods=252).median()
    up = slope > 0
    state = np.where(up & ~stress, 0, np.where(up & stress, 1, np.where(~up & ~stress, 2, 3)))
    return pd.Series(state, index=prices.index).where(slope.notna() & vix.notna())


def hmm_features(prices, aux):
    r = np.log(prices["SPY"]).diff()
    f = pd.DataFrame({
        "ret": r,
        "lvol": np.log(r.rolling(21).std() * math.sqrt(252)),
        "credit": (np.log(prices["LQD"]) - np.log(prices["IEF"])).diff(21),
        "curve": aux["^TNX"] - aux["^IRX"],
    })
    return f


def _logpdf_diag(X, means, var):
    return -0.5 * (np.log(2 * np.pi * var)[None] + (X[:, None, :] - means[None]) ** 2 / var[None]).sum(-1)


def hmm_filtered(prices, aux, n_states, first_year, last_year, seed=0):
    """Forward-filtered state probabilities; params refit every January."""
    from hmmlearn.hmm import GaussianHMM
    feats = hmm_features(prices, aux)
    out = pd.DataFrame(np.nan, index=prices.index, columns=range(n_states))
    for y in range(first_year, last_year + 1):
        tr = feats.loc[f"{y - 10}-01-01": f"{y - 1}-12-31"].dropna()
        if len(tr) < 750:
            continue
        mu, sd = tr.mean(), tr.std()
        m = GaussianHMM(n_components=n_states, covariance_type="diag", n_iter=200, random_state=seed)
        m.fit(((tr - mu) / sd).to_numpy())
        var = np.array([np.diag(c) for c in m.covars_])
        order = np.argsort(m.means_[:, 1])  # by realised-vol feature: 0 calm .. n-1 stressed
        # filter from start of training window through the end of year y
        seg = feats.loc[f"{y - 10}-01-01": f"{y}-12-31"].dropna()
        X = ((seg - mu) / sd).to_numpy()
        ll = _logpdf_diag(X, m.means_, var)
        a = np.log(m.startprob_ + 1e-300) + ll[0]
        probs = np.empty_like(ll)
        logA = np.log(m.transmat_ + 1e-300)
        for t in range(len(X)):
            if t:
                a = np.logaddexp.reduce(a[:, None] + logA, axis=0) + ll[t]
            a -= np.logaddexp.reduce(a)
            probs[t] = np.exp(a)
        p = pd.DataFrame(probs[:, order], index=seg.index)
        yr = p.loc[f"{y}-01-01": f"{y}-12-31"]
        out.loc[yr.index] = yr.to_numpy()
    return out


def hmm_state(probs):
    ok = probs.notna().all(axis=1)
    out = pd.Series(np.nan, index=probs.index)
    out[ok] = probs[ok].to_numpy().argmax(axis=1)
    return out


# ---------------------------------------------------------- allocation
class Engine:
    def __init__(self, prices, aux):
        self.p = prices[[c for c in UNIVERSE if c in prices.columns]]
        self.aux = aux
        self.rets = np.log(self.p).diff()
        self.spy = self.rets["SPY"]
        self._cache = {}

    def _clusters(self, d):
        """Cached per decision date: depends only on data up to d."""
        if d in self._cache:
            return self._cache[d]
        loc = self.p.index.get_loc(d)
        names = eligible(self.p, loc)
        lab, names = clusters_at(self.rets, loc, names)
        hist = self.rets.iloc[: loc + 1]
        groups = {}
        for n, c in lab.items():
            groups.setdefault(c, []).append(n)
        idxs = pd.DataFrame({c: hist[mem].mean(axis=1).fillna(0) for c, mem in groups.items()})
        slopes = kalman_slope_frame(idxs.cumsum(), 252).iloc[-1] if len(groups) else pd.Series(dtype=float)
        s = self.spy.iloc[: loc + 1].iloc[-252:]
        info = {}
        for c, mem in groups.items():
            b = idxs[c].iloc[-252:]
            beta = float(b.cov(s) / s.var()) if s.var() > 0 else 0.0
            info[c] = {"members": mem, "slope": float(slopes[c]), "risk": beta > 0.5, "index": idxs[c]}
        cov = hist[names].iloc[-252:].cov()
        self._cache[d] = (lab, names, info, cov)
        return self._cache[d]

    def base(self, d, trend=True, cluster_filter=None):
        """Return (weights, cov, info, labels) for HRP over (positive-trend) clusters."""
        lab, names, info, cov = self._clusters(d)
        keep = []
        for c, inf in info.items():
            mem, slope = inf["members"], inf["slope"]
            ok = (slope > 0) if trend else True
            if cluster_filter is not None:
                ok = ok and cluster_filter(c, inf)
            if ok:
                keep += mem
        if not keep:
            return pd.Series(dtype=float), cov, info, lab
        w = hrp(cov.loc[keep, keep])
        return w, cov, info, lab

    def scaled(self, d, mult):
        w, cov, info, lab = self.base(d)
        if w.empty:
            return w
        risk = [n for n in w.index if info[lab[n]]["risk"]]
        w = vol_scale(w, cov)
        freed = float(w[risk].sum() * (1 - mult))
        w[risk] *= mult
        loc = self.p.index.get_loc(d)
        defensive = [n for n in eligible(self.p, loc) if n in lab and not info[lab[n]]["risk"] and info[lab[n]]["slope"] > 0]
        if freed > 0 and defensive:
            vol = self.rets.iloc[: loc + 1][defensive].iloc[-63:].std()
            iv = (1 / vol) / (1 / vol).sum()
            w = w.add(iv * freed, fill_value=0)
        tot = w.sum()
        return w / tot if tot > 1 else w

    def learned(self, d, states: pd.Series):
        loc = self.p.index.get_loc(d)
        cur = states.iloc[loc]
        past = states.iloc[:loc].shift(1)  # regime known at the previous close

        def filt(c, inf):
            if pd.isna(cur):
                return True
            days = past.index[(past == cur).to_numpy()]
            r = inf["index"].reindex(days).dropna()
            return True if len(r) < 60 else r.mean() > 0
        w, cov, info, lab = self.base(d, trend=False, cluster_filter=filt)
        return vol_scale(w, cov)


def monthly_decisions(prices, fn, start="2009-11-01"):
    rows = {}
    for d in month_end_dates(prices.index):
        if d < pd.Timestamp(start):
            continue
        rows[d] = fn(d)
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0).sort_index()
