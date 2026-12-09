"""KALMAN-X batch 1: KX03 covariance models, KX04 factor momentum, 2003-2009 holdout. See PROTOCOL.md.

Research only; no live access. Everything at decision d uses data up to and including d.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("kalman_zoo", "kalman_trend_v1", "kalman_robust"):
    sys.path.insert(0, os.path.join(HERE, "..", sub))
import zoo as Z  # noqa: E402
import robust as RB  # noqa: E402
from strategy import backtest, kalman_slope, metrics, month_end_dates  # noqa: E402

WIN = 252
CORE4 = ["SPY", "QQQ", "TLT", "GLD"]
MODELS = ["sample", "ewma", "lw", "factor_diag", "factor_lw", "blend"]
DEV = ("2010-01-01", None)
HOLD = ("2003-07-01", "2009-12-31")
FLOOR = 1e-8


# ------------------------------------------------------------------ covariance models
def ledoit_wolf(x: np.ndarray) -> np.ndarray:
    from sklearn.covariance import LedoitWolf
    return LedoitWolf(assume_centered=False).fit(x).covariance_


def ewma_cov(x: np.ndarray, lam=0.97) -> np.ndarray:
    xc = x - x.mean(0)
    w = lam ** np.arange(len(x))[::-1]
    w = w / w.sum()
    return (xc * w[:, None]).T @ xc


def factor_cov(x: np.ndarray, k=3, resid="lw") -> np.ndarray:
    xc = x - x.mean(0)
    sd = xc.std(0, ddof=1)
    z = xc / sd
    u, s, vt = np.linalg.svd(z, full_matrices=False)
    k = min(k, z.shape[1] - 1)
    load = vt[:k].T                      # standardised loadings (n x k)
    f = z @ load                         # factor scores (T x k)
    res = z - f @ load.T
    fcov = np.cov(f.T, ddof=1).reshape(k, k)
    rcov = ledoit_wolf(res) if resid == "lw" else np.diag(res.var(0, ddof=1))
    corr_like = load @ fcov @ load.T + rcov
    return corr_like * np.outer(sd, sd)


def repair(S: np.ndarray):
    S = (S + S.T) / 2
    e, v = np.linalg.eigh(S)
    if e.min() >= FLOOR:
        return S, 0
    return (v * np.maximum(e, FLOOR)) @ v.T, 1


def forecast(x: np.ndarray, model: str):
    if model == "sample":
        S = np.cov(x.T, ddof=1)
    elif model == "ewma":
        S = ewma_cov(x)
    elif model == "lw":
        S = ledoit_wolf(x)
    elif model == "factor_diag":
        S = factor_cov(x, resid="diag")
    elif model == "factor_lw":
        S = factor_cov(x, resid="lw")
    elif model == "blend":
        S = 0.5 * ledoit_wolf(x) + 0.5 * factor_cov(x, resid="lw")
    else:
        raise KeyError(model)
    return repair(np.atleast_2d(S))


def nll(S: np.ndarray, r: np.ndarray) -> float:
    sign, logdet = np.linalg.slogdet(S)
    inv = np.linalg.inv(S)
    q = np.einsum("ti,ij,tj->t", r, inv, r)
    return float(np.mean(0.5 * (logdet + q)))


def gmv(S: np.ndarray) -> np.ndarray:
    one = np.ones(len(S))
    w = np.linalg.solve(S, one)
    return w / w.sum()


def erc(S: np.ndarray, iters=1000, tol=1e-12) -> np.ndarray:
    """Long-only equal-risk-contribution weights.

    Cyclical coordinate descent on min 0.5 w'Sw - sum(b log w) (Griveau-Billion et al.),
    which keeps every weight positive even with negative correlations; then normalised.
    """
    n = len(S)
    b = np.full(n, 1.0 / n)
    x = 1 / np.sqrt(np.diag(S))
    for _ in range(iters):
        old = x.copy()
        for i in range(n):
            c = S[i] @ x - S[i, i] * x[i]
            x[i] = (-c + math.sqrt(c * c + 4 * S[i, i] * b[i])) / (2 * S[i, i])
        if np.abs(x - old).max() < tol * max(1.0, np.abs(x).max()):
            break
    return x / x.sum()


# ------------------------------------------------------------------ helpers
def log_returns(prices):
    return np.log(prices).diff()


def eligible(prices, rets, d, cols):
    loc = prices.index.get_loc(d)
    if loc < WIN:
        return []
    win = rets.iloc[loc - WIN + 1: loc + 1][cols]
    hist = prices.iloc[: loc + 1][cols].notna().sum()
    return [c for c in cols if hist[c] >= WIN and win[c].notna().all()]


def decision_dates(prices, start="2003-01-01"):
    idx = prices.index
    me = month_end_dates(idx)
    return [d for d in me if d >= pd.Timestamp(start) and idx.get_loc(d) >= WIN and d < idx[-1]]


def in_period(d, per):
    s, e = per
    return d >= pd.Timestamp(s) and (e is None or d <= pd.Timestamp(e))


def block_boot_p(x: np.ndarray, block=6, draws=5000, seed=3, less=True):
    """One-sided p for mean(x) < 0 (less=True) or > 0."""
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    T = len(x)
    if T < 12:
        return None
    rng = np.random.default_rng(seed)
    stat = x.mean()
    c = x - stat
    nb = int(np.ceil(T / block))
    hits = 0
    for _ in range(draws):
        st = rng.integers(0, T, nb)
        ix = (st[:, None] + np.arange(block)[None, :]).ravel()[:T] % T
        m = c[ix].mean()
        hits += (m <= stat) if less else (m >= stat)
    return float((hits + 1) / (draws + 1))


# ------------------------------------------------------------------ KX03
def kx03(prices):
    cols = Z.ETFS + Z.SECTORS
    rets = log_returns(prices[cols])
    simple = prices[cols].pct_change()
    dates = decision_dates(prices)
    rows, gmv_r, erc_r, repairs = [], {m: [] for m in MODELS}, {m: [] for m in MODELS}, {m: 0 for m in MODELS}
    erc_weights = {m: {} for m in MODELS}
    idx = prices.index
    for i, d in enumerate(dates):
        A = eligible(prices, rets, d, cols)
        if len(A) < 5:
            continue
        loc = idx.get_loc(d)
        x = rets.iloc[loc - WIN + 1: loc + 1][A].to_numpy()
        nxt = dates[i + 1] if i + 1 < len(dates) else None
        if nxt is None:
            continue
        fut = rets.loc[idx[loc + 1]: nxt, A]
        fut_s = simple.loc[idx[loc + 1]: nxt, A]
        ok = fut.notna().all(1)
        fut, fut_s = fut[ok].to_numpy(), fut_s[ok]
        c4 = [c for c in CORE4 if c in A]
        row = {"date": d, "n": len(A)}
        for m in MODELS:
            S, rep = forecast(x, m)
            repairs[m] += rep
            row[m] = nll(S, fut)
            w = gmv(S)
            gmv_r[m].append(pd.Series(fut_s.to_numpy() @ w, index=fut_s.index))
            if len(c4) >= 2:
                ii = [A.index(c) for c in c4]
                we = erc(S[np.ix_(ii, ii)])
                erc_r[m].append(pd.Series(fut_s[c4].to_numpy() @ we, index=fut_s.index))
                erc_weights[m][d] = pd.Series(we, index=c4)
        rows.append(row)
    N = pd.DataFrame(rows).set_index("date")
    out = {"repairs": repairs, "months": int(len(N)), "periods": {}}
    for pname, per in (("dev", DEV), ("hold", HOLD)):
        sel = [d for d in N.index if in_period(d, per)]
        sub = N.loc[sel]
        res = {}
        for m in MODELS:
            diff = (sub[m] - sub["lw"]).to_numpy()
            g = pd.concat(gmv_r[m]); g = g[[in_period(t, per) for t in g.index]]
            e = pd.concat(erc_r[m]); e = e[[in_period(t, per) for t in e.index]]
            res[m] = {"mean_nll": round(float(sub[m].mean()), 4),
                      "paired_nll_vs_lw": round(float(diff.mean()), 5),
                      "p_less_vs_lw": None if m == "lw" else block_boot_p(diff),
                      "share_months_better": round(float((diff < 0).mean()), 3),
                      "gmv_vol": round(float(g.std() * math.sqrt(252)), 4),
                      "erc_core4_vol": round(float(e.std() * math.sqrt(252)), 4)}
        out["periods"][pname] = {"months": len(sub), "models": res}
    passing = []
    for m in MODELS:
        if m == "lw":
            continue
        ok = True
        for pname in ("dev", "hold"):
            r = out["periods"][pname]["models"][m]
            lw = out["periods"][pname]["models"]["lw"]
            ok &= (r["paired_nll_vs_lw"] < 0 and r["p_less_vs_lw"] is not None and r["p_less_vs_lw"] < 0.10
                   and r["gmv_vol"] <= lw["gmv_vol"])
        if ok:
            passing.append(m)
    out["passing"] = passing
    best = None
    if passing:
        best = min(passing, key=lambda m: out["periods"]["dev"]["models"][m]["paired_nll_vs_lw"])
    out["model_for_candidate"] = best or "lw"
    return out, erc_weights


# ------------------------------------------------------------------ KX04
def align_sign(cur: np.ndarray, prev: np.ndarray | None, k: int, spy_i: int | None):
    out = cur.copy()
    if k == 0 and spy_i is not None:
        if out[spy_i] < 0:
            out = -out
        return out
    if prev is not None and len(prev) == len(out) and float(out @ prev) < 0:
        out = -out
    return out


def kx04_weights(prices, cash, kind: str, n_fac=3, vt=0.10, gross_cap=2.0):
    cols = Z.ETFS
    rets = log_returns(prices[cols])
    idx = prices.index
    prev = {}
    rows = {}
    for d in decision_dates(prices, start="2002-06-01"):
        A = eligible(prices, rets, d, cols)
        if len(A) < 5:
            continue
        loc = idx.get_loc(d)
        x = rets.iloc[loc - WIN + 1: loc + 1][A].to_numpy()
        z = (x - x.mean(0)) / x.std(0, ddof=1)
        _, _, vt_ = np.linalg.svd(z, full_matrices=False)
        S = ledoit_wolf(x)
        spy_i = A.index("SPY") if "SPY" in A else None
        legs = []
        for k in range(min(n_fac, len(A) - 1)):
            l = vt_[k]
            key = (k, tuple(A))
            p = prev.get(k)
            p = p.reindex(A).to_numpy() if p is not None and set(A) <= set(p.index) else None
            l = align_sign(l, p, k, spy_i)
            prev[k] = pd.Series(l, index=A)
            w = l / np.abs(l).sum()
            path = x @ w                                   # trailing factor returns, today's weights
            if kind == "fm12":
                on = path.sum() > 0
            else:
                sl = kalman_slope(pd.Series(np.cumsum(path)), WIN).to_numpy()
                on = np.isfinite(sl[-1]) and sl[-1] > 0
            if on:
                vol = math.sqrt(max(float(w @ S @ w), 1e-12))
                legs.append(w / vol)
        if not legs:
            rows[d] = pd.Series(dtype=float)
            continue
        W = np.sum(legs, axis=0)
        pv = math.sqrt(max(float(W @ S @ W) * 252, 1e-12))
        W = W * (vt / pv)
        g = np.abs(W).sum()
        if g > gross_cap:
            W = W * gross_cap / g
        rows[d] = pd.Series(W, index=A)
    return pd.DataFrame(rows).T.reindex(columns=prices.columns).fillna(0.0)


# ------------------------------------------------------------------ candidate with ERC leg
def candidate_decisions(prices, aux, erc_w: dict | None):
    dates = RB.decision_dates(prices.index, 0)
    comps = RB.components(prices, aux, RB.BASE, dates)
    if erc_w is not None:
        rp = pd.DataFrame({d: w for d, w in erc_w.items()}).T.reindex(columns=CORE4).fillna(0.0)
        comps["rp"] = rp.reindex(comps["rp"].index).ffill().fillna(0.0)
    return RB.blend(prices, comps, RB.BASE["wts"])


def perf(prices, cash, dec, per, cost=10):
    d = backtest(prices, dec.loc["2002-06-01":], cost, cash)
    return d, metrics(d, *per)


def monthly(d):
    return (1 + d["ret"]).groupby(d.index.to_period("M")).prod() - 1


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    prices, aux, cash = Z.load()
    k3, erc_w = kx03(prices)
    best = k3["model_for_candidate"]
    rep = {"data_last": str(prices.index[-1].date()),
           "first_valid": {c: str(prices[c].first_valid_index().date()) for c in Z.ETFS},
           "kx03": k3}
    # candidate vs candidate_erc
    cand = candidate_decisions(prices, aux, None)
    cand_e = candidate_decisions(prices, aux, erc_w[best])
    spy = Z.static(prices, {"SPY": 1})
    res = {}
    for name, dec in (("candidate", cand), ("candidate_erc", cand_e), ("spy", spy),
                      ("trend_kalman252_ext13", Z.trend_book(prices, Z.EXT13, 252)),
                      ("fm12", kx04_weights(prices, cash, "fm12")),
                      ("fmk", kx04_weights(prices, cash, "fmk"))):
        res[name] = {}
        for pname, per in (("dev", DEV), ("hold", HOLD)):
            d, m = perf(prices, cash, dec, per)
            res[name][pname] = m
            res[name].setdefault("_daily", d)
    adopt = all(res["candidate_erc"][p]["sharpe"] > res["candidate"][p]["sharpe"] for p in ("dev", "hold"))
    fm_pass = all(res["fmk"][p]["sharpe"] > max(res["fm12"][p]["sharpe"], res["trend_kalman252_ext13"][p]["sharpe"])
                  for p in ("dev", "hold"))
    md = monthly(res["fmk"]["_daily"]) - monthly(res["trend_kalman252_ext13"]["_daily"])
    md_dev = md[md.index >= pd.Period("2010-01", "M")].dropna()
    p_fm = block_boot_p(md_dev.to_numpy(), less=False)
    fm_pass = fm_pass and p_fm is not None and p_fm < 0.10
    rep["strategies"] = {k: {p: v[p] for p in ("dev", "hold")} for k, v in res.items()}
    rep["decisions"] = {"kx03_passing": k3["passing"], "erc_model": best,
                        "candidate_erc_adopted": adopt,
                        "kx04_pass": fm_pass, "kx04_p_dev_vs_trend": p_fm}
    # holdout drawdown path of the candidate (first-ever evaluation)
    cd = res["candidate"]["_daily"].loc["2007-06-01":"2009-12-31"]
    eq = (1 + cd["ret"]).cumprod()
    rep["candidate_2008"] = {"max_dd": round(float((eq / eq.cummax() - 1).min()), 4),
                             "return_2008": round(float((1 + res["candidate"]["_daily"].loc["2008", "ret"]).prod() - 1), 4),
                             "spy_2008": round(float((1 + res["spy"]["_daily"].loc["2008", "ret"]).prod() - 1), 4)}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_X_BEGIN"); print(text); print("KALMAN_X_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
