# KALMAN v4 — macro, credit, labour, news-uncertainty and RSI/MACD signals

Frozen 2026-12-09 KST, before any real-data run of these signals. Research only: no broker,
gateway, Neon, Vercel, Drive or LIVE. Free data only; FRED via the TaehoonServer environment
secret `FRED_API_KEY` (never printed).

## Point-in-time rule

Every FRED value is used at its **first-release** value and only from its public date
(ALFRED vintage; for observations older than ALFRED tracking, observation date + fixed lag;
never earlier than observation date + lag, see `research/kalman_v4data/RESULTS.md`).
At decision date d a signal sees only values with public date <= d. Categorical (monthly)
EPU has no vintages: month m is used from the end of month m+1. Prices: yfinance, decision at
close d, trade at close d+1, cost on turnover (10 and 25 bp), uninvested weight earns T-bill.

## New single signals (risk-on = True; portfolio SPY if on, else IEF)

| name | rule (fixed) |
|---|---|
| v4_curve3m | T10Y3M latest > 0 |
| v4_credit_baa | BAA10Y latest < mean of its last 252 observations |
| v4_nfci | NFCI latest <= mean of its last 52 observations |
| v4_claims | ICSA 4-week mean <= 1.2 x min of 4-week means over the prior 52 weeks |
| v4_sahm | UNRATE 3-month mean − min 3-month mean over the prior 12 months < 0.5 |
| v4_realrate | DFII10 change over the last 63 observations < +0.5 pp |
| v4_dollar | DTWEXBGS change over the last 126 observations <= +5% |
| v4_epu | mean of last 30 USEPUINDXD obs <= median of the last 756 obs |
| v4_trade_epu | categorical trade-policy EPU <= median of its last 36 months |

## Technical (fixed parameters RSI 14, MACD 12/26/9)

| name | rule |
|---|---|
| tech_macd_spy | SPY if MACD > signal line, else IEF |
| tech_macd_core4 | CORE4 (SPY QQQ TLT GLD) inverse-vol slots; slot held only if MACD > signal, else cash |
| tech_rsi_spy_mom | SPY if RSI >= 50, else IEF |
| tech_rsi_spy_ob | SPY unless RSI > 70 (then IEF) |
| tech_rsi_core4 | CORE4 inverse-vol slots; slot dropped to cash if RSI > 70 |

## Combinations

- v4_macro_vote: SPY weight = share of the 9 new signals that are on, rest IEF.
- v4_macro_vote12: same over the 9 new + 3 old market signals (curve, credit, VIX).
- combo_trend_v4macro_riskparity: 1/3 Kalman252 CORE4 trend + 1/3 v4_macro_vote + 1/3 risk parity.
- combo4_trend_macro_v4_rp: 1/4 each of trend, old macro_combo, v4_macro_vote, risk parity.

17 new strategies; all 38 zoo strategies are re-run alongside: 55 trials in total.

## Evaluation and decision rules (fixed)

Periods 2010–2026 (main), 2010–2019, 2020–2026, and 2014-04–2026 (first full EPU vintages).
Per strategy: CAGR, vol, Sharpe, max DD, turnover, deflated Sharpe over 55 trials,
v1 criteria. White reality check on monthly excess over SPY, raw and vol-matched, over all 55.

Signal diagnostics: for each single signal, mean next-month (SPY − IEF) return when on vs off,
share of months on, and a Welch t-statistic.

**v4 adds value** only if combo_trend_v4macro_riskparity beats the current candidate
combo_trend_macro_riskparity on Sharpe in both 2010–2019 and 2020–2026, and the paired monthly
difference has block-bootstrap (6-month blocks, 5,000 draws) one-sided p < 0.10.
Otherwise the candidate stays unchanged. Nothing is re-tuned after the run.

## Erratum (2026-12-09, after the run; no result changed)

The count above is wrong. The code defines **18** new strategies, not 17:

- 9 single signals
- 2 votes
- 2 combinations
- 5 technical

So the run evaluated 38 + 18 = **56** trials. The deflated Sharpe and both reality checks used all 56 columns of the monthly return matrix, which is the correct denominator. Only the text above miscounted. Raised in the KALMAN-X plan review (G08).
