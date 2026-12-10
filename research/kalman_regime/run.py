"""Run the cluster + regime study and print a JSON report. See PROTOCOL.md."""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

import regime as R
import zoo
from strategy import backtest, metrics

START = "2010-01-01"


def build(prices, aux, cash):
    eng = R.Engine(prices, aux)
    last = prices.index[-1].year
    rule = R.rule_regime(prices, aux)
    p2 = R.hmm_filtered(prices, aux, 2, 2009, last)
    p3 = R.hmm_filtered(prices, aux, 3, 2009, last)
    s2 = R.hmm_state(p2)

    def at(series, d):
        return series.loc[d]
    mult_rule = {0: 1.0, 1: 0.6, 2: 0.5, 3: 0.2}
    S = {}
    md = lambda f: R.monthly_decisions(prices, f)  # noqa: E731

    def base_scaled(d):
        w, cov, info, lab = eng.base(d)
        return R.vol_scale(w, cov)
    S["S1_hrp_all"] = md(lambda d: R.vol_scale(*eng.base(d, trend=False)[:2]))
    S["S2_hrp_cluster_trend"] = md(base_scaled)
    S["S3_S2_rule_scaling"] = md(lambda d: eng.scaled(d, mult_rule.get(at(rule, d), 1.0)) if pd.notna(at(rule, d)) else base_scaled(d))
    S["S4_S2_hmm2_scaling"] = md(lambda d: eng.scaled(d, float(1 - p2.loc[d, 1])) if p2.loc[d].notna().all() else base_scaled(d))
    S["S5_S2_hmm3_scaling"] = md(lambda d: eng.scaled(d, float(1 - p3.loc[d, 2] - 0.5 * p3.loc[d, 1])) if p3.loc[d].notna().all() else base_scaled(d))
    S["S6_learned_rule"] = md(lambda d: eng.learned(d, rule))
    S["S7_learned_hmm2"] = md(lambda d: eng.learned(d, s2))
    Z = zoo.strategies(prices, aux, cash)
    v1 = Z["trend_kalman252_core4"]
    s8 = v1.copy()
    for d in s8.index:
        if d in p2.index and p2.loc[d].notna().all():
            m = float(1 - p2.loc[d, 1])
            s8.loc[d, ["SPY", "QQQ"]] *= m
    S["S8_v1_hmm2_scaling"] = s8
    S["B_spy"] = Z["static_spy"]
    S["B_v1_trend_core4"] = v1
    S["B_combo_trend_macro_rp"] = Z["combo_trend_macro_riskparity"]
    return S, rule, p2, p3


def diagnostics(prices, rule, p2, p3):
    spy = prices["SPY"]
    me = [d for d in zoo.month_end_dates(prices.index) if d >= pd.Timestamp(START)]
    rows = []
    for d in me:
        loc = prices.index.get_loc(d)
        if loc + 22 >= len(prices):
            continue
        fwd = float(spy.iloc[loc + 22] / spy.iloc[loc + 1] - 1)
        rv = float(np.log(spy.iloc[loc + 1: loc + 23]).diff().std() * np.sqrt(252))
        rows.append({"date": d, "fwd": fwd, "rv": rv, "rule": rule.loc[d],
                     "hmm2": int(np.argmax(p2.loc[d].to_numpy())) if p2.loc[d].notna().all() else None,
                     "hmm3": int(np.argmax(p3.loc[d].to_numpy())) if p3.loc[d].notna().all() else None})
    df = pd.DataFrame(rows).set_index("date")
    out = {}
    for k in ("rule", "hmm2", "hmm3"):
        g = df.dropna(subset=[k]).groupby(k)
        out[k] = {str(int(s)): {"months": int(len(x)), "fwd21_mean": round(float(x["fwd"].mean()), 4),
                                "fwd21_vol_ann": round(float(x["rv"].mean()), 3),
                                "fwd21_worst": round(float(x["fwd"].min()), 4)} for s, x in g}
    risk_off = {"rule": df["rule"].isin([2, 3]), "hmm2": df["hmm2"] == 1, "hmm3": df["hmm3"] == 2}
    out["risk_off_share"] = {k: {"2020-02..2020-04": round(float(v.loc["2020-02":"2020-04"].mean()), 2),
                                 "2022": round(float(v.loc["2022"].mean()), 2),
                                 "all": round(float(v.mean()), 2)} for k, v in risk_off.items()}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv")
    ap.add_argument("--out")
    a = ap.parse_args()
    prices, aux, cash = zoo.load(a.csv)
    S, rule, p2, p3 = build(prices, aux, cash)
    periods = {"2010_2026": (START, None), "2010_2019": (START, "2019-12-31"), "2020_2026": ("2020-01-01", None)}
    res, mret = {}, {}
    for k, dec in S.items():
        dec = dec.loc["2009-11-01":]
        r = {}
        for c in (10, 25):
            daily = backtest(prices, dec, c, cash)
            r[f"{c}bp"] = {p: metrics(daily, s, e) for p, (s, e) in periods.items()}
            if c == 10:
                mret[k] = zoo.monthly(daily.loc[START:])
        res[k] = r
    M = pd.DataFrame(mret).dropna().iloc[1:-1]
    cand = [k for k in M.columns if k.startswith("S")]
    scaled = M.mul(M["B_spy"].std() / M.std(), axis=1)
    p_rc, t_rc = zoo.reality_check(scaled[cand].sub(scaled["B_spy"], axis=0))
    msr = (M.mean() / M.std(ddof=1)).to_numpy()
    spy = res["B_spy"]
    table = []
    for k, v in res.items():
        f, f25 = v["10bp"]["2010_2026"], v["25bp"]["2010_2026"]
        s = spy["10bp"]
        crit = (f["sharpe"] > s["2010_2026"]["sharpe"] and abs(f["max_drawdown"]) <= .6 * abs(s["2010_2026"]["max_drawdown"])
                and f["cagr"] >= s["2010_2026"]["cagr"] - .04 and f25["sharpe"] > s["2010_2026"]["sharpe"]
                and abs(f25["max_drawdown"]) <= .6 * abs(s["2010_2026"]["max_drawdown"]))
        dsr = zoo.deflated_sharpe(M[k], msr, len(cand) + 38)  # count zoo trials too
        robust = (crit and dsr >= .95 and v["10bp"]["2010_2019"]["sharpe"] > s["2010_2019"]["sharpe"]
                  and v["10bp"]["2020_2026"]["sharpe"] > s["2020_2026"]["sharpe"])
        table.append({"strategy": k, "cagr": f["cagr"], "vol": f["vol"], "sharpe": f["sharpe"], "mdd": f["max_drawdown"],
                      "turnover": f["turnover_per_year"], "sharpe_25bp": f25["sharpe"],
                      "sharpe_10_19": v["10bp"]["2010_2019"]["sharpe"], "mdd_10_19": v["10bp"]["2010_2019"]["max_drawdown"],
                      "sharpe_20_26": v["10bp"]["2020_2026"]["sharpe"], "mdd_20_26": v["10bp"]["2020_2026"]["max_drawdown"],
                      "dsr": round(dsr, 3), "v1_criteria": crit, "robust": robust})
    t = {r["strategy"]: r for r in table}
    regime_value = {}
    for k in ("S3_S2_rule_scaling", "S4_S2_hmm2_scaling", "S5_S2_hmm3_scaling"):
        b, x = t["S2_hrp_cluster_trend"], t[k]
        regime_value[k] = all(x[f"sharpe_{p}"] > b[f"sharpe_{p}"] and x[f"mdd_{p}"] > b[f"mdd_{p}"] for p in ("10_19", "20_26"))
    rep = {"table": sorted(table, key=lambda r: -r["sharpe"]),
           "reality_check_vol_matched_vs_spy": {"p_value_best": round(p_rc, 4), "max_t": round(t_rc, 2)},
           "regime_adds_value_vs_S2": regime_value,
           "regime_diagnostics": diagnostics(prices, rule, p2, p3)}
    text = json.dumps(rep, indent=1, default=str)
    print("KALMAN_REGIME_BEGIN"); print(text); print("KALMAN_REGIME_END")
    if a.out:
        open(a.out, "w").write(text)


if __name__ == "__main__":
    main()
