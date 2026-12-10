"""KALMAN-X batch 3: KX02 target-oriented factors (PLS + Kalman), KX06 forecast combination.

See PROTOCOL_BATCH3.md. Research only; a forecast dated d uses data up to d and labels matured by d.
"""
from __future__ import annotations

import argparse
import json
import math

import numpy as np
import pandas as pd
from sklearn.cross_decomposition import PLSRegression

import kx as K
from kx import Z, month_end_dates

TARGETS = ["SPY", "QQQ", "TLT", "GLD"]
H = 21
MIN_TRAIN = 36
SINGLE = ["ridge", "pcr3", "pls2", "pls2k"]
MODELS = ["hist"] + SINGLE + ["eq", "dmspe"]
THETA = 0.9
Q_R = 0.1


# ------------------------------------------------------------------ data
def features(prices, aux):
    lp = np.log(prices[Z.ETFS])
    f = {}
    for h in (21, 63, 252):
        r = lp.diff(h)
        for c in Z.ETFS:
            f[f"mom{h}_{c}"] = r[c]
    tnx, irx, vix = aux["^TNX"], aux["^IRX"], aux["^VIX"]
    f["tnx"], f["tnx_d63"] = tnx, tnx.diff(63)
    f["irx"], f["irx_d63"] = irx, irx.diff(63)
    f["curve"] = tnx - irx
    f["vix"] = vix
    f["vix_ratio"] = np.log(vix.rolling(20).mean() / vix.rolling(252).mean())
    f["hyg_ief63"] = (lp["HYG"] - lp["IEF"]).diff(63)
    d1 = lp[TARGETS].diff()
    for c in TARGETS:
        f[f"rv63_{c}"] = d1[c].rolling(63).std() * math.sqrt(252)
    return pd.DataFrame(f, index=prices.index)


def labels(prices):
    """y at d = log P(d+22) - log P(d+1); label_end = d+22 (positions)."""
    lp = np.log(prices[TARGETS])
    y = lp.shift(-(H + 1)) - lp.shift(-1)
    return y


def forecast_dates(prices):
    idx = prices.index
    return [d for d in month_end_dates(idx) if idx.get_loc(d) >= 252]


# ------------------------------------------------------------------ models
def local_level(x: np.ndarray, q_r=Q_R) -> np.ndarray:
    """Causal local-level Kalman filter per column, r = 1, q = q_r."""
    x = np.atleast_2d(x.T).T
    out = np.empty_like(x, dtype=float)
    for j in range(x.shape[1]):
        m, P = x[0, j], 1.0
        for t in range(x.shape[0]):
            if t:
                P = P + q_r
                k = P / (P + 1.0)
                m = m + k * (x[t, j] - m)
                P = (1 - k) * P
            out[t, j] = m
    return out


def _ols(X, y):
    A = np.column_stack([np.ones(len(X)), X])
    return np.linalg.lstsq(A, y, rcond=None)[0]


def _ridge_fit(X, y, alpha):
    mu = y.mean()
    b = np.linalg.solve(X.T @ X + alpha * np.eye(X.shape[1]), X.T @ (y - mu))
    return mu, b


def fit_predict(Xall: np.ndarray, train_mask: np.ndarray, y: np.ndarray):
    """Xall: rows = all month-ends up to and including d (last row = d). y aligned, NaN where unmatured."""
    tr = np.where(train_mask)[0]
    Xtr, ytr, x0 = Xall[tr], y[tr], Xall[-1]
    mu, sd = Xtr.mean(0), Xtr.std(0)
    keep = sd > 0
    Z_ = (Xall[:, keep] - mu[keep]) / sd[keep]
    Ztr, z0 = Z_[tr], Z_[-1]
    out = {"hist": float(ytr.mean())}
    # ridge, alpha by last-24 inner holdout
    best, best_a = None, 10.0
    if len(tr) >= 24 + 12:
        for a in (1.0, 10.0, 100.0, 1000.0):
            m0, b = _ridge_fit(Ztr[:-24], ytr[:-24], a)
            e = float(np.mean((ytr[-24:] - m0 - Ztr[-24:] @ b) ** 2))
            if best is None or e < best:
                best, best_a = e, a
    m0, b = _ridge_fit(Ztr, ytr, best_a)
    out["ridge"] = float(m0 + z0 @ b)
    # PCR3
    U, S, Vt = np.linalg.svd(Ztr - Ztr.mean(0), full_matrices=False)
    k = min(3, Vt.shape[0])
    P = Vt[:k].T
    c = _ols(Ztr @ P, ytr)
    out["pcr3"] = float(c[0] + (z0 @ P) @ c[1:])
    # PLS2 and PLS2 + Kalman
    pls = PLSRegression(n_components=2, scale=False).fit(Ztr, ytr)
    out["pls2"] = float(np.ravel(pls.predict(z0[None, :]))[0])
    scores = pls.transform(Z_)                       # all month-ends up to d, frozen train loadings
    filt = local_level(scores)
    c = _ols(filt[tr], ytr)
    out["pls2k"] = float(c[0] + filt[-1] @ c[1:])
    return out


# ------------------------------------------------------------------ driver
def run_forecasts(prices, aux):
    F = features(prices, aux)
    Y = labels(prices)
    idx = prices.index
    dates = forecast_dates(prices)
    pos = {d: idx.get_loc(d) for d in dates}
    rows = []
    for i, d in enumerate(dates):
        past = dates[: i + 1]
        Xdf = F.loc[past]
        for a in TARGETS:
            yv = np.array([Y.at[p, a] if pos[p] + H + 1 <= pos[d] else np.nan for p in past])
            mask = np.isfinite(yv)
            ok_cols = Xdf.columns[Xdf[mask].notna().all() & Xdf.iloc[-1].notna()] if mask.any() else []
            if mask.sum() < MIN_TRAIN or len(ok_cols) < 3:
                continue
            sub = Xdf[ok_cols]
            rowmask = sub.notna().all(axis=1).to_numpy()
            # rows used for scores must be complete; training rows are complete by construction
            keep_rows = rowmask
            Xall = sub[keep_rows].to_numpy()
            tm = mask[keep_rows]
            fc = fit_predict(Xall, tm, np.where(tm, yv[keep_rows], np.nan))
            rows.append({"date": d, "asset": a, "y": Y.at[d, a], "n_train": int(tm.sum()),
                         "n_feat": len(ok_cols), **fc})
    fcs = pd.DataFrame(rows)
    return combine(fcs, pos, dates)


def combine(fcs, pos, dates):
    """Add eq and dmspe columns using only errors matured by each forecast date."""
    fcs = fcs.sort_values(["asset", "date"]).reset_index(drop=True)
    fcs["eq"] = fcs[SINGLE].mean(axis=1)
    dm = []
    for a, g in fcs.groupby("asset", sort=False):
        g = g.reset_index()
        for j, r in g.iterrows():
            d = r["date"]
            prior = g[(g["date"] < d) & g["y"].notna()]
            prior = prior[[pos[p] + H + 1 <= pos[d] for p in prior["date"]]]
            if len(prior) < 12:
                dm.append((r["index"], float(r[SINGLE].mean())))
                continue
            age = np.arange(len(prior))[::-1]
            disc = THETA ** age
            mspe = np.array([np.sum(disc * (prior["y"].to_numpy() - prior[m].to_numpy()) ** 2) for m in SINGLE])
            w = (1 / mspe) / np.sum(1 / mspe)
            dm.append((r["index"], float(np.dot(w, r[SINGLE].to_numpy(float)))))
    s = pd.Series(dict(dm))
    fcs["dmspe"] = s.reindex(fcs.index).to_numpy()
    return fcs


def evaluate(fcs, per):
    sub = fcs[np.array([K.in_period(d, per) for d in fcs["date"]]) & fcs["y"].notna().to_numpy()]
    out = {"forecasts": int(len(sub)),
           "first": str(sub["date"].min().date()) if len(sub) else None,
           "months": int(sub["date"].nunique()), "models": {}}
    if not len(sub):
        return out
    y, yb = sub["y"].to_numpy(), sub["hist"].to_numpy()
    for m in MODELS[1:]:
        yh = sub[m].to_numpy()
        r2 = 1 - np.sum((y - yh) ** 2) / np.sum((y - yb) ** 2)
        cw = (y - yb) ** 2 - ((y - yh) ** 2 - (yb - yh) ** 2)
        cw_m = pd.Series(cw, index=sub["date"].to_numpy()).groupby(level=0).mean().to_numpy()
        per_asset = {}
        for a in TARGETS:
            s = sub[sub["asset"] == a]
            if len(s) > 12:
                per_asset[a] = round(float(1 - np.sum((s["y"] - s[m]) ** 2) / np.sum((s["y"] - s["hist"]) ** 2)), 4)
        out["models"][m] = {"oos_r2": round(float(r2), 4), "cw_p": K.block_boot_p(cw_m, less=False),
                            "oos_r2_by_asset": per_asset}
    return out


def timing(fcs, prices, cash, per, model, gamma=3.0):
    """Campbell-Thompson style monthly timing; reported only."""
    lr = np.log(prices[TARGETS]).diff()
    simple = prices[TARGETS].pct_change()
    idx = prices.index
    rets = []
    for d, g in fcs[[K.in_period(x, per) for x in fcs["date"]]].groupby("date"):
        loc = idx.get_loc(d)
        if loc + H + 1 >= len(idx):
            continue
        var = lr.iloc[loc - 251: loc + 1].var() * H
        hold = idx[loc + 2: loc + H + 2]
        port = 0.0
        for _, r in g.iterrows():
            a = r["asset"]
            w = float(np.clip(r[model] / (gamma * var[a]), 0, 1.5)) if var[a] > 0 else 0.0
            ra = float((1 + simple.loc[hold, a]).prod() - 1)
            rc = float((1 + cash.loc[hold]).prod() - 1)
            port += (w * ra + (1 - w) * rc - rc) / len(TARGETS)
        rets.append(port)
    r = np.array(rets)
    return round(float(r.mean() / r.std(ddof=1) * math.sqrt(12)), 3) if len(r) > 2 and r.std() > 0 else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    prices, aux, cash = Z.load()
    fcs = run_forecasts(prices, aux)
    rep = {"data_last": str(prices.index[-1].date()), "periods": {}}
    for pname, per in (("dev", K.DEV), ("hold", K.HOLD)):
        ev = evaluate(fcs, per)
        ev["timing_excess_sharpe"] = {m: timing(fcs, prices, cash, per, m) for m in MODELS}
        rep["periods"][pname] = ev

    def ok(m):
        return all(rep["periods"][p]["models"].get(m, {}).get("oos_r2", -1) > 0
                   and (rep["periods"][p]["models"][m]["cw_p"] or 1) < 0.10 for p in ("dev", "hold"))
    dev = rep["periods"]["dev"]["models"]
    kx02 = ok("pls2k") and dev["pls2k"]["oos_r2"] >= dev["ridge"]["oos_r2"]
    best_single = max(dev[m]["oos_r2"] for m in SINGLE)
    kx06 = any(ok(m) and dev[m]["oos_r2"] > best_single for m in ("eq", "dmspe"))
    rep["decisions"] = {"kx02_pass": bool(kx02), "kx06_pass": bool(kx06),
                        "best_single_dev": best_single}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_X3_BEGIN"); print(text); print("KALMAN_X3_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
