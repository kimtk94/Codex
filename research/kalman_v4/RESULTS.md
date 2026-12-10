# KALMAN v4 results (run 48098665017, commit f113d1c, data to latest close)

Protocol: `PROTOCOL.md` (frozen before the run). 56 strategies, 202 months, 10 bp unless noted.
FRED via the TaehoonServer `FRED_API_KEY`; first-release values only, from their public date.

## Decision rule outcome: **v4 does not add value; the candidate stays unchanged**

| | 2010–26 Sharpe | 2010–19 | 2020–26 | 2014–26 | CAGR | MDD |
|---|---|---|---|---|---|---|
| candidate combo_trend_macro_riskparity | 1.09 | 1.24 | 0.94 | 1.02 | 10.2% | −18.8% |
| challenger combo_trend_v4macro_riskparity | 1.07 | 1.28 | 0.88 | 1.00 | 10.0% | −18.8% |

- **Paired monthly difference:** −0.011 pp per month. The one-sided block-bootstrap p is 0.65.
- **Why it fails the rule:** the challenger is better in 2010–19 but worse in 2020–26, so it does not pass.
- **Four-way blend:** combo4_trend_macro_v4_rp has a Sharpe of 1.05 and p = 0.72.

## Multiple testing over all 56

| Reality check vs SPY | p |
|---|---|
| Raw | 0.998 |
| Vol-matched | 0.66 |

No strategy's edge over SPY survives the correction.

## Single-signal diagnostics (next-month SPY−IEF, on vs off, 2001–2026)

| signal | share on | on | off | Welch t |
|---|---|---|---|---|
| v4_realrate (real-yield shock) | 93% | +0.81% | −1.70% | 1.40 |
| v4_nfci | 60% | +0.90% | +0.19% | 1.09 |
| v4_trade_epu | 47% | +0.84% | +0.39% | 0.75 |
| v4_dollar | 87% | +0.74% | −0.28% | 0.68 |
| v4_credit_baa | 59% | +0.71% | +0.43% | 0.40 |
| v4_sahm | 80% | +0.60% | +0.58% | 0.02 |
| v4_claims | 83% | +0.60% | +0.61% | −0.01 |
| v4_curve3m | 83% | +0.55% | +0.83% | −0.35 |
| v4_epu (daily news) | 38% | +0.36% | +0.75% | −0.67 |

- **No signal reaches |t| ≥ 2.**
- **High daily EPU is followed by better equity returns**, not worse. This is the same pattern seen in the regime study: stress is followed by higher returns.

## Technical (RSI 14, MACD 12/26/9)

| strategy | Sharpe | 25 bp | turnover/yr |
|---|---|---|---|
| tech_rsi_core4 | 1.06 | 1.02 | 2.5 |
| tech_rsi_spy_ob | 0.86 | 0.83 | 3.1 |
| tech_rsi_spy_mom | 0.46 | 0.35 | 9.6 |
| tech_macd_core4 | 0.23 | 0.07 | 7.4 |
| tech_macd_spy | 0.09 | −0.11 | 15.4 |

**tech_rsi_core4**
- It is plain risk parity (Sharpe 1.08) with an overbought filter, and the filter slightly lowers it.
- It is weaker in 2020–26 (0.78 vs 0.85).

**MACD**
- It trades often, and costs erase whatever it earns.
- It is the worst trend measure tested, well below the Kalman 252 trend book (1.01).

## Signals at the latest decision

| | Signals |
|---|---|
| **Risk-on** | curve3m, credit_baa, claims, sahm, realrate, dollar, trade_epu, old_curve |
| **Risk-off** | nfci, epu, old_credit, old_vix |

This is reported only. Nothing was re-tuned.
