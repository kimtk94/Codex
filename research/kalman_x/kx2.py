"""KALMAN-X batch 2: KX05 sector residual mean reversion, KX01 DFM covariance. See PROTOCOL_BATCH2.md.

Research only; no live access. Everything decided at close d uses data up to and including d.
"""
from __future__ import annotations

import argparse
import json
import math
import warnings

import numpy as np
import pandas as pd

import kx as K
from kx import Z, backtest, metrics

SECT9 = ["XLK", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB"]
L5 = 60
BMAX = math.exp(-math.log(2) / 30)
S_OPEN, S_CLOSE = 1.25, 0.50
DFM_YEARS, DFM_MIN_OBS, DFM_MAXITER = 3, 252, 300


# ------------------------------------------------------------------ KX05
def ou_signal(rs: np.ndarray, rm: np.ndarray):
    """Return (beta, s, b). s is None when the OU fit is invalid (half-life >= 30 or b <= 0)."""
    X = np.column_stack([np.ones(len(rm)), rm])
    alpha, beta = np.linalg.lstsq(X, rs, rcond=None)[0]
    eps = rs - alpha - beta * rm
    xc = np.cumsum(eps)
    x0, x1 = xc[:-1], xc[1:]
    v = np.var(x0)
    if v <= 0:
        return beta, None, None
    b = float(np.mean((x0 - x0.mean()) * (x1 - x1.mean())) / v)
    a = float(x1.mean() - b * x0.mean())
    if not (0 < b < BMAX):
        return beta, None, b
    eta = x1 - a - b * x0
    seq = float(np.std(eta, ddof=1) / math.sqrt(1 - b * b))
    if seq <= 0:
        return beta, None, b
    m = a / (1 - b)
    return float(beta), float((xc[-1] - m) / seq), b


def step_state(pos: int, s):
    """Avellaneda-Lee hysteresis. pos in {-1,0,1}."""
    if s is None:
        return 0
    if pos == 0:
        return 1 if s < -S_OPEN else (-1 if s > S_OPEN else 0)
    if pos == 1:
        return 0 if s > -S_CLOSE else 1
    return 0 if s < S_CLOSE else -1


def kx05_weights(prices):
    cols = SECT9 + ["SPY"]
    lr = np.log(prices[cols]).diff()
    arr = lr.to_numpy()
    spy = arr[:, -1]
    idx = prices.index
    pos = np.zeros(len(SECT9), int)
    rows, stats = {}, {"days": 0, "valid": 0, "open": 0}
    for t in range(L5, len(idx)):
        rm = spy[t - L5 + 1: t + 1]
        if np.isnan(rm).any():
            continue
        w = np.zeros(len(cols))
        for i in range(len(SECT9)):
            rs = arr[t - L5 + 1: t + 1, i]
            if np.isnan(rs).any():
                pos[i] = 0
                continue
            beta, s, _ = ou_signal(rs, rm)
            stats["days"] += 1
            stats["valid"] += s is not None
            pos[i] = step_state(pos[i], s)
            if pos[i]:
                w[i] = pos[i] / 9
                w[-1] -= pos[i] * beta / 9
        stats["open"] += int((pos != 0).sum())
        rows[idx[t]] = w
    dec = pd.DataFrame.from_dict(rows, orient="index", columns=cols)
    n_dates = max(len(dec), 1)
    info = {"share_valid": round(stats["valid"] / max(stats["days"], 1), 3),
            "avg_open_positions": round(stats["open"] / n_dates, 2)}
    return dec.reindex(columns=prices.columns).fillna(0.0), info


def excess_sharpe(d, cash, per):
    s, e = per
    x = d.loc[s:e] if e else d.loc[s:]
    ex = x["ret"] - cash.reindex(x.index).fillna(0.0)
    sd = ex.std(ddof=1)
    return round(float(ex.mean() / sd * math.sqrt(252)), 3) if sd > 0 else None


def sleeve_blend(r1: pd.Series, r2: pd.Series, w1=0.8):
    """Two sleeves rebalanced to w1/(1-w1) at each month start, drifting within the month."""
    df = pd.concat([r1, r2], axis=1, keys=["a", "b"]).dropna()
    out, va, vb, cur = [], w1, 1 - w1, None
    for t, (ra, rb) in zip(df.index, df.to_numpy()):
        m = (t.year, t.month)
        if m != cur:
            tot = va + vb
            va, vb, cur = w1 * tot, (1 - w1) * tot, m
        tot0 = va + vb
        va, vb = va * (1 + ra), vb * (1 + rb)
        out.append((va + vb) / tot0 - 1)
    return pd.DataFrame({"ret": out, "turnover": 0.0, "gross": 1.0}, index=df.index)


# ------------------------------------------------------------------ KX01
def _fit_dfm(train: pd.DataFrame):
    from statsmodels.tools.sm_exceptions import ConvergenceWarning
    from statsmodels.tsa.statespace.dynamic_factor_mq import DynamicFactorMQ
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        mod = DynamicFactorMQ(train.reset_index(drop=True), factors=2, factor_orders=1,
                              idiosyncratic_ar1=False, standardize=True)
        res = mod.fit(maxiter=DFM_MAXITER, disp=False)
    if any(issubclass(c.category, ConvergenceWarning) for c in caught):
        raise RuntimeError("convergence warning")
    if res.mle_retvals.get("iter", 0) >= DFM_MAXITER:
        raise RuntimeError("hit maxiter")
    return res


def _mat(x):
    x = np.asarray(x)
    return x[..., 0] if x.ndim == 3 else x


def dfm_cov(res, n_train: int, new: pd.DataFrame):
    """One-step-ahead observation covariance (raw units) after filtering `new` with frozen params."""
    if len(new):
        new = new.copy()
        new.index = pd.RangeIndex(n_train, n_train + len(new))
        r = res.extend(new, retain_standardization=True)
    else:
        r = res
    ssm = r.model.ssm
    T, R, Q = _mat(ssm["transition"]), _mat(ssm["selection"]), _mat(ssm["state_cov"])
    Zm, H = _mat(ssm["design"]), _mat(ssm["obs_cov"])
    P = r.filter_results.filtered_state_cov[:, :, -1]
    Pp = T @ P @ T.T + R @ Q @ R.T
    S = Zm @ Pp @ Zm.T + H
    sd = np.asarray(res.model._endog_std, float)
    S = S * np.outer(sd, sd)
    S = (S + S.T) / 2
    if not np.all(np.isfinite(S)) or np.linalg.eigvalsh(S).min() <= 0:
        raise RuntimeError("bad covariance")
    return S


def dfm_forecasts(prices, dates, cols, fit=_fit_dfm):
    """Map decision date -> (assets, Sigma or None). None means fallback to lw. Also returns fit log."""
    rets = K.log_returns(prices[cols])
    idx = prices.index
    out, log, cache = {}, [], {}
    for d in dates:
        y = d.year
        if y not in cache:
            tr = rets.loc[f"{y - DFM_YEARS}-01-01": f"{y - 1}-12-31"]
            assets = [c for c in cols if tr[c].notna().sum() >= DFM_MIN_OBS]
            entry = {"year": y, "assets": len(assets), "status": "ok"}
            res = None
            if len(assets) >= 5:
                try:
                    res = fit(tr[assets])
                except Exception as e:  # noqa: BLE001  any failure -> lw fallback, counted
                    entry["status"] = f"fail: {str(e)[:60]}"
            else:
                entry["status"] = "skipped"
            cache[y] = (assets, res, len(tr))
            log.append(entry)
        assets, res, n_tr = cache[y]
        if res is None:
            out[d] = (assets, None)
            continue
        new = rets.loc[f"{y}-01-01": d, assets]
        try:
            out[d] = (assets, dfm_cov(res, n_tr, new))
        except Exception:  # noqa: BLE001
            out[d] = (assets, None)
            log.append({"year": y, "date": str(d.date()), "status": "fail: forecast"})
    return out, log


def kx01(prices, fit=_fit_dfm):
    cols = Z.ETFS
    rets = K.log_returns(prices[cols])
    simple = prices[cols].pct_change()
    dates = K.decision_dates(prices)
    fc, log = dfm_forecasts(prices, dates, cols, fit)
    idx = prices.index
    rows, gm = [], {m: [] for m in ("dfm", "lw", "factor_lw")}
    for i, d in enumerate(dates[:-1]):
        assets, S_dfm = fc[d]
        if not assets:
            continue
        A = [c for c in K.eligible(prices, rets, d, cols) if c in assets]
        yr_ok = len(assets) >= 5 and len(A) >= 5
        if not yr_ok:
            continue
        loc = idx.get_loc(d)
        x = rets.iloc[loc - K.WIN + 1: loc + 1][A].to_numpy()
        nxt = dates[i + 1]
        fut = rets.loc[idx[loc + 1]: nxt, A]
        fut_s = simple.loc[idx[loc + 1]: nxt, A]
        ok = fut.notna().all(1)
        fut, fut_s = fut[ok].to_numpy(), fut_s[ok]
        S = {"lw": K.forecast(x, "lw")[0], "factor_lw": K.forecast(x, "factor_lw")[0]}
        fell = S_dfm is None
        if fell:
            S["dfm"] = S["lw"]
        else:
            ii = [assets.index(c) for c in A]
            S["dfm"] = S_dfm[np.ix_(ii, ii)]
        row = {"date": d, "n": len(A), "fallback": fell}
        for m, Sm in S.items():
            row[m] = K.nll(Sm, fut)
            gm[m].append(pd.Series(fut_s.to_numpy() @ K.gmv(Sm), index=fut_s.index))
        rows.append(row)
    N = pd.DataFrame(rows).set_index("date")
    fits = [e for e in log if "date" not in e and e["status"] != "skipped"]
    fails = [e for e in fits if e["status"] != "ok"]
    fail_rate = len(fails) / max(len(fits), 1)
    out = {"fit_log": log, "fits": len(fits), "fit_failures": len(fails),
           "fail_rate": round(fail_rate, 3), "periods": {}}
    ok_all = fail_rate < 0.20
    for pname, per in (("dev", K.DEV), ("hold", K.HOLD)):
        sub = N.loc[[d for d in N.index if K.in_period(d, per)]]
        res = {"months": int(len(sub)), "fallback_months": int(sub["fallback"].sum()) if len(sub) else 0}
        for ref in ("lw", "factor_lw"):
            diff = (sub["dfm"] - sub[ref]).to_numpy()
            res[f"paired_nll_vs_{ref}"] = round(float(diff.mean()), 5) if len(diff) else None
            res[f"p_less_vs_{ref}"] = K.block_boot_p(diff)
            res[f"share_months_better_vs_{ref}"] = round(float((diff < 0).mean()), 3) if len(diff) else None
        for m in gm:
            g = pd.concat(gm[m]) if gm[m] else pd.Series(dtype=float)
            g = g[[K.in_period(t, per) for t in g.index]]
            res[f"gmv_vol_{m}"] = round(float(g.std() * math.sqrt(252)), 4) if len(g) > 1 else None
        p = res["p_less_vs_lw"]
        ok_all &= res["paired_nll_vs_lw"] is not None and res["paired_nll_vs_lw"] < 0 and p is not None and p < 0.10
        out["periods"][pname] = res
    out["pass"] = bool(ok_all)
    return out


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    prices, aux, cash = Z.load()
    rep = {"data_last": str(prices.index[-1].date())}

    dec5, info5 = kx05_weights(prices)
    cand = K.candidate_decisions(prices, aux, None)
    cd = backtest(prices, cand.loc["2002-06-01":], 10, cash)
    k5 = {"info": info5, "runs": {}}
    pass5 = True
    for cost in (10, 25):
        d5 = backtest(prices, dec5, cost, cash)
        for pname, per in (("dev", K.DEV), ("hold", K.HOLD)):
            m = metrics(d5, *per)
            m["excess_sharpe"] = excess_sharpe(d5, cash, per)
            k5["runs"][f"{pname}_{cost}bp"] = m
            es = m["excess_sharpe"]
            pass5 &= es is not None and (es >= 0.5 if cost == 10 else es > 0)
        if cost == 10:
            d5_10 = d5
    k5["pass"] = bool(pass5)
    bl = sleeve_blend(cd["ret"], d5_10["ret"], 0.8)
    k5["blend_80_20"] = {}
    for pname, per in (("dev", K.DEV), ("hold", K.HOLD)):
        mb, mc = metrics(bl, *per), metrics(cd, *per)
        k5["blend_80_20"][pname] = {
            "blend": {k: mb[k] for k in ("cagr", "vol", "sharpe", "max_drawdown")} | {"excess_sharpe": excess_sharpe(bl, cash, per)},
            "candidate": {k: mc[k] for k in ("cagr", "vol", "sharpe", "max_drawdown")} | {"excess_sharpe": excess_sharpe(cd, cash, per)}}
    s, e = K.HOLD
    k5["corr_with_spy_dev"] = round(float(d5_10["ret"].loc["2010-01-01":].corr(prices["SPY"].pct_change().loc["2010-01-01":])), 3)
    k5["corr_with_spy_hold"] = round(float(d5_10["ret"].loc[s:e].corr(prices["SPY"].pct_change().loc[s:e])), 3)
    rep["kx05"] = k5
    rep["kx01"] = kx01(prices)
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_X2_BEGIN"); print(text); print("KALMAN_X2_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
