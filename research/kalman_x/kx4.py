"""KALMAN-X batch 4: feature selection for next-month CORE4 return forecasts. See PROTOCOL_BATCH4.md.

Research only; a forecast dated d uses data up to d and labels matured by d.
"""
from __future__ import annotations

import argparse
import json
import warnings

import numpy as np
import pandas as pd
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import ElasticNet

import kx as K
import kx3 as K3
from kx import Z

MODELS = ["hist", "econ5", "enet", "uni", "uni_ct"]
ALPHAS = [1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 1e-1]


def econ_cols(asset):
    return ["curve", "hyg_ief63", "vix_ratio", f"mom252_{asset}", "tnx_d63"]


def _ols_pred(X, y, x0):
    A = np.column_stack([np.ones(len(X)), X])
    c = np.linalg.lstsq(A, y, rcond=None)[0]
    return float(c[0] + np.atleast_1d(x0) @ c[1:])


def _enet(Z_, y, a):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ConvergenceWarning)
        return ElasticNet(alpha=a, l1_ratio=0.5, max_iter=20000).fit(Z_, y)


def fit_predict4(Xtr: np.ndarray, ytr: np.ndarray, x0: np.ndarray, cols: list, asset: str):
    mu, sd = Xtr.mean(0), Xtr.std(0)
    keep = sd > 0
    cols = [c for c, k in zip(cols, keep) if k]
    Ztr, z0 = (Xtr[:, keep] - mu[keep]) / sd[keep], (x0[keep] - mu[keep]) / sd[keep]
    out = {"hist": float(ytr.mean())}
    ec = [i for i, c in enumerate(cols) if c in econ_cols(asset)]
    out["econ5"] = _ols_pred(Ztr[:, ec], ytr, z0[ec]) if ec else out["hist"]
    best, best_a = None, ALPHAS[2]
    if len(ytr) >= 36:
        for a in ALPHAS:
            m = _enet(Ztr[:-24], ytr[:-24], a)
            e = float(np.mean((ytr[-24:] - m.predict(Ztr[-24:])) ** 2))
            if best is None or e < best:
                best, best_a = e, a
    m = _enet(Ztr, ytr, best_a)
    out["enet"] = float(m.predict(z0[None, :])[0]) if np.any(m.coef_ != 0) else out["hist"]
    out["enet_nsel"] = int(np.sum(m.coef_ != 0))
    uni = np.array([_ols_pred(Ztr[:, j], ytr, z0[j]) for j in range(Ztr.shape[1])])
    out["uni"] = float(uni.mean())
    out["uni_ct"] = float(np.maximum(uni, 0).mean())
    return out


def run_forecasts4(prices, aux):
    F = K3.features(prices, aux)
    Y = K3.labels(prices)
    idx = prices.index
    dates = K3.forecast_dates(prices)
    pos = {d: idx.get_loc(d) for d in dates}
    rows = []
    for i, d in enumerate(dates):
        past = dates[: i + 1]
        Xdf = F.loc[past]
        for a in K3.TARGETS:
            yv = np.array([Y.at[p, a] if pos[p] + K3.H + 1 <= pos[d] else np.nan for p in past])
            mask = np.isfinite(yv)
            if mask.sum() < K3.MIN_TRAIN:
                continue
            ok_cols = list(Xdf.columns[Xdf[mask].notna().all() & Xdf.iloc[-1].notna()])
            if len(ok_cols) < 3:
                continue
            fc = fit_predict4(Xdf.loc[mask, ok_cols].to_numpy(), yv[mask],
                              Xdf[ok_cols].iloc[-1].to_numpy(), ok_cols, a)
            rows.append({"date": d, "asset": a, "y": Y.at[d, a], "n_train": int(mask.sum()),
                         "n_feat": len(ok_cols), **fc})
    return pd.DataFrame(rows)


def evaluate4(fcs, per):
    sel = np.array([K.in_period(d, per) for d in fcs["date"]]) & fcs["y"].notna().to_numpy()
    sub = fcs[sel]
    out = {"forecasts": int(len(sub)), "months": int(sub["date"].nunique()),
           "first": str(sub["date"].min().date()) if len(sub) else None, "models": {}}
    if not len(sub):
        return out
    y, yb = sub["y"].to_numpy(), sub["hist"].to_numpy()
    for m in MODELS[1:]:
        yh = sub[m].to_numpy()
        cw = (y - yb) ** 2 - ((y - yh) ** 2 - (yb - yh) ** 2)
        cw_m = pd.Series(cw, index=sub["date"].to_numpy()).groupby(level=0).mean().to_numpy()
        by = {a: round(float(1 - np.sum((s["y"] - s[m]) ** 2) / np.sum((s["y"] - s["hist"]) ** 2)), 4)
              for a, s in sub.groupby("asset") if len(s) > 12}
        out["models"][m] = {"oos_r2": round(float(1 - np.sum((y - yh) ** 2) / np.sum((y - yb) ** 2)), 4),
                            "cw_p": K.block_boot_p(cw_m, less=False), "oos_r2_by_asset": by}
    out["enet_nsel_mean"] = round(float(sub["enet_nsel"].mean()), 2)
    out["enet_nsel_zero_share"] = round(float((sub["enet_nsel"] == 0).mean()), 3)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    prices, aux, cash = Z.load()
    fcs = run_forecasts4(prices, aux)
    rep = {"data_last": str(prices.index[-1].date()), "periods": {}}
    for pname, per in (("dev", K.DEV), ("hold", K.HOLD)):
        ev = evaluate4(fcs, per)
        ev["timing_excess_sharpe"] = {m: K3.timing(fcs, prices, cash, per, m) for m in MODELS}
        rep["periods"][pname] = ev
    passing = [m for m in MODELS[1:]
               if all(rep["periods"][p]["models"][m]["oos_r2"] > 0
                      and (rep["periods"][p]["models"][m]["cw_p"] or 1) < 0.025 for p in ("dev", "hold"))]
    rep["decisions"] = {"passing": passing}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_X4_BEGIN"); print(text); print("KALMAN_X4_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
