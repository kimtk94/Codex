"""KALMAN v4: macro / credit / labour / news-uncertainty and RSI/MACD signals. See PROTOCOL.md.

Point-in-time: FRED values at first release from their public date only.
Research only; no live access.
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

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ("kalman_zoo", "kalman_trend_v1", "kalman_v4data"):
    sys.path.insert(0, os.path.join(HERE, "..", sub))
import zoo as Z  # noqa: E402
import v4data as D  # noqa: E402
import indicators as I  # noqa: E402
from strategy import backtest, metrics  # noqa: E402

FRED_USED = ["T10Y3M", "BAA10Y", "NFCI", "ICSA", "UNRATE", "DFII10", "DTWEXBGS", "USEPUINDXD"]
NEW_SIGNALS = ["v4_curve3m", "v4_credit_baa", "v4_nfci", "v4_claims", "v4_sahm",
               "v4_realrate", "v4_dollar", "v4_epu", "v4_trade_epu"]
TRADE_COL = "9. Trade policy"


# ------------------------------------------------------------------ PIT data
class PIT:
    """First-release histories; `hist(sid, d)` returns only values public at d."""

    def __init__(self, firsts: dict[str, pd.DataFrame], trade: pd.Series | None):
        self.f = {}
        for sid, fr in firsts.items():
            fr = fr.dropna(subset=["first_value"]).sort_index()
            self.f[sid] = (fr["first_value"], fr["first_public"])
        # categorical EPU month m (indexed at month end) is public at the end of month m+1
        self.trade = None
        if trade is not None:
            t = trade.dropna().sort_index()
            self.trade = (t, t.index + pd.offsets.MonthEnd(1))

    def hist(self, sid: str, d: pd.Timestamp) -> pd.Series:
        v, pub = self.f[sid] if sid != "TRADE" else self.trade
        return v[pub <= d]


def signal_at(pit: PIT, name: str, d: pd.Timestamp):
    """Risk-on flag at decision d, or None when not enough public history."""
    def h(sid, n):
        x = pit.hist(sid, d)
        return x if len(x) >= n else None
    if name == "v4_curve3m":
        x = h("T10Y3M", 1)
        return None if x is None else bool(x.iloc[-1] > 0)
    if name == "v4_credit_baa":
        x = h("BAA10Y", 252)
        return None if x is None else bool(x.iloc[-1] < x.iloc[-252:].mean())
    if name == "v4_nfci":
        x = h("NFCI", 52)
        return None if x is None else bool(x.iloc[-1] <= x.iloc[-52:].mean())
    if name == "v4_claims":
        x = h("ICSA", 60)
        if x is None:
            return None
        m4 = x.rolling(4).mean().dropna()
        return bool(m4.iloc[-1] <= 1.2 * m4.iloc[-53:-1].min())
    if name == "v4_sahm":
        x = h("UNRATE", 16)
        if x is None:
            return None
        m3 = x.rolling(3).mean().dropna()
        return bool(m3.iloc[-1] - m3.iloc[-13:-1].min() < 0.5)
    if name == "v4_realrate":
        x = h("DFII10", 64)
        return None if x is None else bool(x.iloc[-1] - x.iloc[-64] < 0.5)
    if name == "v4_dollar":
        x = h("DTWEXBGS", 127)
        return None if x is None else bool(x.iloc[-1] / x.iloc[-127] - 1 <= 0.05)
    if name == "v4_epu":
        x = h("USEPUINDXD", 756)
        return None if x is None else bool(x.iloc[-30:].mean() <= x.iloc[-756:].median())
    if name == "v4_trade_epu":
        if pit.trade is None:
            return None
        x = h("TRADE", 36)
        return None if x is None else bool(x.iloc[-1] <= x.iloc[-36:].median())
    raise KeyError(name)


def signal_table(pit: PIT, dates) -> pd.DataFrame:
    return pd.DataFrame({n: {d: signal_at(pit, n, d) for d in dates} for n in NEW_SIGNALS})


def old_signal_table(prices, aux, dates) -> pd.DataFrame:
    curve = aux["^TNX"] - aux["^IRX"]
    ratio = np.log(prices["HYG"]) - np.log(prices["IEF"])
    credit = ratio - ratio.rolling(200, min_periods=200).mean()
    vix = aux["^VIX"]
    vs = vix.rolling(20).mean() - vix.rolling(252, min_periods=252).mean()
    return pd.DataFrame({"old_curve": {d: bool(curve.at[d] > 0) for d in dates},
                         "old_credit": {d: bool(credit.at[d] > 0) if pd.notna(credit.at[d]) else True for d in dates},
                         "old_vix": {d: bool(vs.at[d] < 0) if pd.notna(vs.at[d]) else True for d in dates}})


# ------------------------------------------------------------------ strategies
def switch_from(prices, flags: pd.Series):
    rows = {}
    for d, on in flags.items():
        if on is None or (isinstance(on, float) and math.isnan(on)):
            rows[d] = pd.Series({"SPY": 1.0})          # no public history yet: default risk-on
        else:
            rows[d] = pd.Series({"SPY": 1.0} if on else {"IEF": 1.0})
    return Z.frame(prices, rows)


def vote_from(prices, table: pd.DataFrame):
    rows = {}
    for d, r in table.iterrows():
        v = [bool(x) for x in r.values if x is not None and not (isinstance(x, float) and math.isnan(x))]
        s = sum(v) / len(v) if v else 1.0
        rows[d] = pd.Series({"SPY": s, "IEF": 1 - s})
    return Z.frame(prices, rows)


def slots(prices, cols, keep, vol_window=63):
    """Inverse-vol slots over `cols`; a slot not kept goes to cash."""
    r = np.log(prices[cols]).diff()
    vol = r.rolling(vol_window, min_periods=vol_window).std()
    rows = {}
    for d in Z.mends(prices):
        c = [x for x in Z.ok(prices, d, cols) if pd.notna(vol.at[d, x]) and vol.at[d, x] > 0]
        if not c:
            continue
        iv = 1 / vol.loc[d, c]
        w = iv / iv.sum()
        rows[d] = w[[x for x in c if keep(x, d)]]
    return Z.frame(prices, rows)


def tech_strategies(prices):
    S = {}
    md = {c: I.macd(prices[c].dropna()) for c in Z.CORE4}
    rs = {c: I.rsi(prices[c].dropna()) for c in Z.CORE4}

    def m_on(c, d):
        x = md[c]
        return d in x.index and pd.notna(x.at[d, "hist"]) and x.at[d, "hist"] > 0

    def r_val(c, d):
        x = rs[c]
        return x.at[d] if d in x.index else np.nan

    dates = Z.mends(prices)
    S["tech_macd_spy"] = switch_from(prices, pd.Series({d: m_on("SPY", d) for d in dates}))
    S["tech_macd_core4"] = slots(prices, Z.CORE4, m_on)
    S["tech_rsi_spy_mom"] = switch_from(prices, pd.Series({d: bool(r_val("SPY", d) >= 50) for d in dates}))
    S["tech_rsi_spy_ob"] = switch_from(prices, pd.Series({d: not bool(r_val("SPY", d) > 70) for d in dates}))
    S["tech_rsi_core4"] = slots(prices, Z.CORE4, lambda c, d: not bool(r_val(c, d) > 70))
    return S


def v4_strategies(prices, aux, pit: PIT, base: dict):
    dates = Z.mends(prices)
    new = signal_table(pit, dates)
    old = old_signal_table(prices, aux, dates)
    S = {n: switch_from(prices, new[n]) for n in NEW_SIGNALS}
    S["v4_macro_vote"] = vote_from(prices, new)
    S["v4_macro_vote12"] = vote_from(prices, pd.concat([new, old], axis=1))
    S["combo_trend_v4macro_riskparity"] = Z.blend(prices, [(1/3, base["trend_kalman252_core4"]),
                                                           (1/3, S["v4_macro_vote"]),
                                                           (1/3, base["riskparity_core4"])])
    S["combo4_trend_macro_v4_rp"] = Z.blend(prices, [(.25, base["trend_kalman252_core4"]),
                                                     (.25, base["macro_combo"]),
                                                     (.25, S["v4_macro_vote"]),
                                                     (.25, base["riskparity_core4"])])
    S.update(tech_strategies(prices))
    return S, new, old


# ------------------------------------------------------------------ statistics
def paired_bootstrap(diff: pd.Series, block=6, draws=5000, seed=1):
    """One-sided p for mean(diff) > 0, centred circular block bootstrap."""
    x = diff.to_numpy()
    T = len(x)
    rng = np.random.default_rng(seed)
    stat = x.mean()
    c = x - stat
    nb = int(np.ceil(T / block))
    hits = 0
    for _ in range(draws):
        st = rng.integers(0, T, nb)
        ix = (st[:, None] + np.arange(block)[None, :]).ravel()[:T] % T
        if c[ix].mean() >= stat:
            hits += 1
    return float((hits + 1) / (draws + 1)), float(stat)


def signal_diagnostics(prices, table: pd.DataFrame):
    """Next-month SPY minus IEF log return when the signal is on vs off."""
    lp = np.log(prices[["SPY", "IEF"]])
    dates = list(table.index)
    out = {}
    nxt = {}
    for i, d in enumerate(dates[:-1]):
        a, b = lp.index.get_loc(d) + 1, lp.index.get_loc(dates[i + 1]) + 1
        if b < len(lp):
            nxt[d] = (lp.iloc[b] - lp.iloc[a]).pipe(lambda r: r["SPY"] - r["IEF"])
    nxt = pd.Series(nxt)
    for n in table.columns:
        f = table[n].reindex(nxt.index)
        ok = f.notna()
        on, off = nxt[ok & (f == True)], nxt[ok & (f == False)]  # noqa: E712
        t = None
        if len(on) > 2 and len(off) > 2:
            t = (on.mean() - off.mean()) / math.sqrt(on.var() / len(on) + off.var() / len(off))
        out[n] = {"months": int(ok.sum()), "share_on": round(float((f[ok] == True).mean()), 3) if ok.any() else None,  # noqa: E712
                  "spy_minus_ief_on": round(float(on.mean()), 4) if len(on) else None,
                  "spy_minus_ief_off": round(float(off.mean()), 4) if len(off) else None,
                  "welch_t": round(float(t), 2) if t is not None else None,
                  "first_month": str(f[ok].index.min().date()) if ok.any() else None}
    return out


# ------------------------------------------------------------------ data
def load_pit(key: str) -> tuple[PIT, dict]:
    import requests
    s = requests.Session()
    firsts, audit = {}, {}
    for sid in FRED_USED:
        freq, lag, _ = D.SERIES[sid]
        v, digest = D.fred_vintages(sid, key, s)
        firsts[sid] = D.first_release(v, lag)
        audit[sid] = {"sha256": digest, "obs": int(len(firsts[sid])),
                      "assumed_lag_obs": int(firsts[sid]["assumed_lag"].sum())}
    trade = None
    try:
        b = D.fetch_bytes(D.EPU_CAT)
        cat, _ = D.parse_epu_categorical(b)
        trade = cat[TRADE_COL] if TRADE_COL in cat.columns else None
        audit["epu_categorical"] = {"sha256": D.sha(b), "trade_col": TRADE_COL in cat.columns}
    except Exception as e:  # noqa: BLE001
        audit["epu_categorical"] = {"error": str(e)}
    return PIT(firsts, trade), audit


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    key = (os.environ.get("FRED_API_KEY") or "").strip()
    if not key:
        raise SystemExit("fail-closed: FRED_API_KEY not available")
    prices, aux, cash = Z.load()
    pit, audit = load_pit(key)
    base = Z.strategies(prices, aux, cash)
    new, sig_new, sig_old = v4_strategies(prices, aux, pit, base)
    S = {**base, **new}
    periods = {"2010_2026": (Z.START, None), "2010_2019": (Z.START, "2019-12-31"),
               "2020_2026": ("2020-01-01", None), "2014_2026": ("2014-04-01", None)}
    rows, mret = {}, {}
    for name, dec in S.items():
        dec = dec.loc[pd.Timestamp(Z.START) - pd.Timedelta(days=40):]
        res = {}
        for c in (10, 25):
            daily = backtest(prices, dec, c, cash)
            res[f"{c}bp"] = {k: metrics(daily, s, e) for k, (s, e) in periods.items()}
            if c == 10:
                mret[name] = Z.monthly(daily.loc[Z.START:])
        rows[name] = res
    M = pd.DataFrame(mret).dropna().iloc[1:-1]
    ex = M.sub(M["static_spy"], axis=0).drop(columns=["static_spy"])
    p_rc, st_rc = Z.reality_check(ex)
    sc = M.mul(M["static_spy"].std() / M.std(), axis=1)
    p_rcv, st_rcv = Z.reality_check(sc.sub(sc["static_spy"], axis=0).drop(columns=["static_spy"]))
    msr = (M.mean() / M.std(ddof=1)).to_numpy()
    dsr = {k: round(Z.deflated_sharpe(M[k], msr, M.shape[1]), 3) for k in M.columns}
    spy = rows["static_spy"]["10bp"]["2010_2026"]
    table = []
    for k, v in rows.items():
        f, f25 = v["10bp"]["2010_2026"], v["25bp"]["2010_2026"]
        table.append({"strategy": k, "new": k in new, "cagr": f["cagr"], "vol": f["vol"],
                      "sharpe": f["sharpe"], "mdd": f["max_drawdown"], "turnover": f["turnover_per_year"],
                      "sharpe_25bp": f25["sharpe"], "cagr_25bp": f25["cagr"],
                      "sharpe_2010_19": v["10bp"]["2010_2019"]["sharpe"],
                      "sharpe_2020_26": v["10bp"]["2020_2026"]["sharpe"],
                      "sharpe_2014_26": v["10bp"]["2014_2026"]["sharpe"],
                      "mdd_2020_26": v["10bp"]["2020_2026"]["max_drawdown"], "dsr": dsr.get(k),
                      "v1_criteria_pass": bool(f["sharpe"] > spy["sharpe"]
                                               and abs(f["max_drawdown"]) <= .6 * abs(spy["max_drawdown"])
                                               and f["cagr"] >= spy["cagr"] - .04
                                               and f25["sharpe"] > spy["sharpe"]
                                               and abs(f25["max_drawdown"]) <= .6 * abs(spy["max_drawdown"]))})
    table.sort(key=lambda r: -r["sharpe"])
    # decision rule
    cand, chal = "combo_trend_macro_riskparity", "combo_trend_v4macro_riskparity"
    p_pair, mean_diff = paired_bootstrap(M[chal] - M[cand])
    rc, rh = rows[cand]["10bp"], rows[chal]["10bp"]
    adds = bool(rh["2010_2019"]["sharpe"] > rc["2010_2019"]["sharpe"]
                and rh["2020_2026"]["sharpe"] > rc["2020_2026"]["sharpe"] and p_pair < 0.10)
    pairs4 = {}
    for alt in ("combo4_trend_macro_v4_rp",):
        pp, md = paired_bootstrap(M[alt] - M[cand])
        pairs4[alt] = {"p": round(pp, 4), "mean_monthly_diff": round(md, 5),
                       "sharpe_2010_19": rows[alt]["10bp"]["2010_2019"]["sharpe"],
                       "sharpe_2020_26": rows[alt]["10bp"]["2020_2026"]["sharpe"]}
    sig_all = pd.concat([sig_new, sig_old], axis=1)
    rep = {"data": {"prices_last": str(prices.index[-1].date()),
                    "prices_sha256": hashlib.sha256(prices.round(6).to_csv().encode()).hexdigest(),
                    "fred": audit},
           "n_strategies": len(S), "months": len(M),
           "reality_check_vs_spy": {"p": round(p_rc, 4), "max_t": round(st_rc, 2)},
           "reality_check_vol_matched_vs_spy": {"p": round(p_rcv, 4), "max_t": round(st_rcv, 2)},
           "decision": {"candidate": cand, "challenger": chal,
                        "cand_sharpe": {k: rc[k]["sharpe"] for k in ("2010_2026", "2010_2019", "2020_2026", "2014_2026")},
                        "chal_sharpe": {k: rh[k]["sharpe"] for k in ("2010_2026", "2010_2019", "2020_2026", "2014_2026")},
                        "paired_p": round(p_pair, 4), "mean_monthly_diff": round(mean_diff, 5),
                        "v4_adds_value": adds, "other": pairs4},
           "signal_diagnostics": signal_diagnostics(prices, sig_all),
           "signal_last": {k: (None if v is None else bool(v)) for k, v in sig_all.iloc[-1].items()},
           "signal_corr": sig_all.astype(float).corr().round(2).to_dict(),
           "table": table}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_V4_BEGIN"); print(text); print("KALMAN_V4_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
