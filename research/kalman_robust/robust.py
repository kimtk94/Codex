"""Robustness study of the candidate blend + paper weights. See PROTOCOL.md. Research only."""
from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("kalman_zoo", "kalman_trend_v1"):
    sys.path.insert(0, os.path.join(HERE, "..", sub))
import zoo as Z  # noqa: E402
from strategy import TRADING_DAYS, backtest, kalman_slope_frame, metrics, month_end_dates  # noqa: E402

CORE4 = ["SPY", "QQQ", "TLT", "GLD"]
BASE = dict(P=252, vt=0.10, rp_win=63, credit_ma=200, vix=(20, 252), wts=(1/3, 1/3, 1/3),
            bonds="TLT", offset=0, delay=0, cost=10)


def decision_dates(idx: pd.DatetimeIndex, offset: int, warm: int = 260):
    """Month-end closes, moved `offset` sessions earlier; only dates with `warm` history."""
    out = []
    for d in month_end_dates(idx):
        loc = idx.get_loc(d) - offset
        if loc >= warm:
            out.append(idx[loc])
    return pd.DatetimeIndex(sorted(set(out)))


def trend_w(prices, cols, P, vt, dates, vol_window=63, min_history=252):
    logp = np.log(prices[cols])
    rets = logp.diff()
    score = kalman_slope_frame(logp, P)
    counts = prices[cols].notna().cumsum()
    rows = {}
    for d in dates:
        loc = prices.index.get_loc(d)
        win = rets.iloc[loc - vol_window + 1: loc + 1]
        sc, hist = score.loc[d], counts.iloc[loc]
        held = [c for c in cols if np.isfinite(sc[c]) and sc[c] > 0 and hist[c] >= min_history
                and win[c].notna().all()]
        w = pd.Series(0.0, index=cols)
        if held:
            vol = win[held].std(ddof=1)
            if (vol > 0).all():
                raw = (1 / vol) / (1 / vol).sum()
                cov = win[held].cov().to_numpy() * TRADING_DAYS
                pv = float(np.sqrt(raw.to_numpy() @ cov @ raw.to_numpy()))
                w[held] = raw * (min(1.0, vt / pv) if pv > 0 else 0.0)
        rows[d] = w
    return pd.DataFrame(rows).T


def rp_w(prices, cols, win, dates):
    r = np.log(prices[cols]).diff()
    vol = r.rolling(win, min_periods=win).std()
    counts = prices[cols].notna().cumsum()
    rows = {}
    for d in dates:
        c = [x for x in cols if counts.at[d, x] >= 252 and pd.notna(vol.at[d, x]) and vol.at[d, x] > 0]
        if c:
            iv = 1 / vol.loc[d, c]
            rows[d] = (iv / iv.sum()).reindex(cols).fillna(0.0)
    return pd.DataFrame(rows).T


def macro_w(prices, aux, credit_ma, vix, dates, detail=False):
    curve = aux["^TNX"] - aux["^IRX"]
    ratio = np.log(prices["HYG"]) - np.log(prices["IEF"])
    credit = ratio - ratio.rolling(credit_ma, min_periods=credit_ma).mean()
    v = aux["^VIX"]
    vs = v.rolling(vix[0]).mean() - v.rolling(vix[1], min_periods=vix[1]).mean()
    rows, sig = {}, {}
    for d in dates:
        s = {"curve": bool(curve.at[d] > 0),
             "credit": bool(credit.at[d] > 0) if pd.notna(credit.at[d]) else True,
             "vix": bool(vs.at[d] < 0) if pd.notna(vs.at[d]) else True}
        k = sum(s.values()) / 3
        rows[d] = pd.Series({"SPY": k, "IEF": 1 - k})
        sig[d] = s
    out = pd.DataFrame(rows).T
    return (out, sig) if detail else out


def components(prices, aux, p, dates):
    cols = CORE4 if p["bonds"] == "TLT" else ["SPY", "QQQ", "IEF", "GLD"]
    return {"trend": trend_w(prices, cols, p["P"], p["vt"], dates),
            "macro": macro_w(prices, aux, p["credit_ma"], p["vix"], dates),
            "rp": rp_w(prices, cols, p["rp_win"], dates)}


def blend(prices, comps, wts):
    idx = sorted(set().union(*[set(c.index) for c in comps.values()]))
    out = None
    for (name, c), w in zip(comps.items(), wts):
        if w == 0:
            continue
        x = w * c.reindex(index=idx, columns=prices.columns).fillna(0.0)
        out = x if out is None else out + x
    return out


def run(prices, aux, cash, p, start=Z.START):
    dates = decision_dates(prices.index, p["offset"])
    dec = blend(prices, components(prices, aux, p, dates), p["wts"])
    if p["delay"]:
        idx = prices.index
        dec.index = pd.DatetimeIndex([idx[min(idx.get_loc(d) + p["delay"], len(idx) - 1)] for d in dec.index])
        dec = dec[~dec.index.duplicated(keep="last")]
    dec = dec.loc[pd.Timestamp(start) - pd.Timedelta(days=40):]
    return backtest(prices, dec, p["cost"], cash)


def variants():
    V = {"base": {}}
    for P in (126, 189, 378, 504):
        V[f"P{P}"] = {"P": P}
    for vt in (0.08, 0.12):
        V[f"vt{int(vt*100)}"] = {"vt": vt}
    for w in (21, 126, 252):
        V[f"rpwin{w}"] = {"rp_win": w}
    for m in (100, 300):
        V[f"creditma{m}"] = {"credit_ma": m}
    for vx in ((10, 126), (60, 504)):
        V[f"vix{vx[0]}_{vx[1]}"] = {"vix": vx}
    V["w_trend"] = {"wts": (.5, .25, .25)}
    V["w_macro"] = {"wts": (.25, .5, .25)}
    V["w_rp"] = {"wts": (.25, .25, .5)}
    V["loo_no_trend"] = {"wts": (0, .5, .5)}
    V["loo_no_macro"] = {"wts": (.5, 0, .5)}
    V["loo_no_rp"] = {"wts": (.5, .5, 0)}
    V["bonds_ief"] = {"bonds": "IEF"}
    for o in (5, 10, 15):
        V[f"offset{o}"] = {"offset": o}
    V["delay1"] = {"delay": 1}
    for c in (0, 25, 50):
        V[f"cost{c}"] = {"cost": c}
    return V


def stationary_bootstrap_ci(m: pd.DataFrame, fn, draws=5000, mean_block=6, seed=0, q=(0.05, 0.95)):
    rng = np.random.default_rng(seed)
    X = m.to_numpy()
    T = len(X)
    p = 1 / mean_block
    vals = []
    for _ in range(draws):
        ix = np.empty(T, dtype=int)
        ix[0] = rng.integers(T)
        for t in range(1, T):
            ix[t] = rng.integers(T) if rng.random() < p else (ix[t - 1] + 1) % T
        vals.append(fn(pd.DataFrame(X[ix], columns=m.columns)))
    return [round(float(np.quantile(vals, x)), 3) for x in q]


def ann_sharpe(r):
    return float(r.mean() / r.std(ddof=1) * math.sqrt(12))


def paper(prices, aux):
    """Target weights at the last complete month-end and a preview at the latest close."""
    idx = prices.index
    me = month_end_dates(idx)
    last_close = idx[-1]
    last_full = me[-1] if (last_close + pd.offsets.BDay(1)).month != last_close.month else me[-2]
    out = {}
    for label, d in (("last_month_end", last_full), ("preview_latest_close", last_close)):
        dates = pd.DatetimeIndex([d])
        comps = components(prices, aux, BASE, dates)
        _, sig = macro_w(prices, aux, BASE["credit_ma"], BASE["vix"], dates, detail=True)
        tot = blend(prices, comps, BASE["wts"]).iloc[0]
        tot = tot[tot.abs() > 1e-9].round(4)
        out[label] = {"date": str(d.date()),
                      "components": {k: {c: round(float(x), 4) for c, x in v.iloc[0].items() if abs(x) > 1e-9}
                                     for k, v in comps.items()},
                      "macro_signals": sig[d],
                      "blend": {k: float(v) for k, v in tot.items()},
                      "cash_tbill": round(float(1 - tot.sum()), 4)}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    prices, aux, cash = Z.load()
    periods = {"2010_2026": (Z.START, None), "2010_2019": (Z.START, "2019-12-31"), "2020_2026": ("2020-01-01", None)}
    spy = backtest(prices, Z.static(prices, {"SPY": 1}).loc["2009-11-01":], 10, cash)
    s6040 = backtest(prices, Z.static(prices, {"SPY": .6, "IEF": .4}).loc["2009-11-01":], 10, cash)
    spy_m = {k: metrics(spy, s, e) for k, (s, e) in periods.items()}
    rows, base_daily = {}, None
    for name, ch in variants().items():
        p = {**BASE, **ch}
        d = run(prices, aux, cash, p)
        if name == "base":
            base_daily = d
        rows[name] = {k: metrics(d, s, e) for k, (s, e) in periods.items()}
    spy_sh = spy_m["2010_2026"]["sharpe"]
    sh = {k: v["2010_2026"]["sharpe"] for k, v in rows.items()}
    oat = [k for k in sh if k not in ("base", "cost0", "cost25", "cost50")]
    good = [k for k in oat if sh[k] >= 0.90 and sh[k] > spy_sh]
    timing = [sh["base"]] + [sh[f"offset{o}"] for o in (5, 10, 15)]
    crit = {
        "c1_share_variants_ok": round(len(good) / len(oat), 3),
        "c1_pass": len(good) / len(oat) >= 0.8,
        "c2_cost50_sharpe": sh["cost50"], "c2_pass": sh["cost50"] > spy_sh,
        "c3_delay_ratio": round(sh["delay1"] / sh["base"], 3), "c3_pass": sh["delay1"] >= 0.9 * sh["base"],
        "c4_timing_range": round(max(timing) - min(timing), 3), "c4_pass": max(timing) - min(timing) <= 0.15,
        "c5_loo": {k: sh[k] for k in ("loo_no_trend", "loo_no_macro", "loo_no_rp")},
        "c5_pass": all(sh[k] >= 0.90 for k in ("loo_no_trend", "loo_no_macro", "loo_no_rp")),
        "failing_variants": [k for k in oat if k not in good],
    }
    crit["all_pass"] = all(crit[k] for k in ("c1_pass", "c2_pass", "c3_pass", "c4_pass", "c5_pass"))
    M = pd.DataFrame({"cand": Z.monthly(base_daily.loc[Z.START:]), "spy": Z.monthly(spy.loc[Z.START:]),
                      "s6040": Z.monthly(s6040.loc[Z.START:])}).dropna().iloc[1:-1]
    roll = pd.DataFrame({c: M[c].rolling(36).apply(ann_sharpe, raw=False) for c in ("cand", "spy")}).dropna()
    boot = {"sharpe_cand": stationary_bootstrap_ci(M, lambda x: ann_sharpe(x["cand"])),
            "sharpe_minus_spy": stationary_bootstrap_ci(M, lambda x: ann_sharpe(x["cand"]) - ann_sharpe(x["spy"])),
            "sharpe_minus_6040": stationary_bootstrap_ci(M, lambda x: ann_sharpe(x["cand"]) - ann_sharpe(x["s6040"]))}
    yearly = {}
    for y, g in M.groupby(M.index.year):
        yearly[int(y)] = {c: round(float((1 + g[c]).prod() - 1), 4) for c in M.columns}
    rep = {"data_last": str(prices.index[-1].date()), "months": len(M),
           "spy": spy_m, "variants": rows, "criteria": crit,
           "rolling36": {"share_cand_above_spy": round(float((roll["cand"] > roll["spy"]).mean()), 3),
                         "min_cand": round(float(roll["cand"].min()), 2),
                         "min_cand_end": str(roll["cand"].idxmin()),
                         "last_cand": round(float(roll["cand"].iloc[-1]), 2),
                         "last_spy": round(float(roll["spy"].iloc[-1]), 2)},
           "bootstrap_90ci": boot, "calendar_years": yearly, "paper_weights": paper(prices, aux)}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_ROBUST_BEGIN"); print(text); print("KALMAN_ROBUST_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
