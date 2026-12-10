# KALMAN Trend v1 — pre-registered protocol

Frozen 2026-12-08 KST, before any real price data was loaded on this branch.
Research only: no broker, gateway, Neon, Vercel, Drive or LIVE changes.

## Why this design

Earlier KALMAN work forecast single-stock direction over 1 hour to 4 days
(R5.1 LIVE, Daily20, tick grid). After costs those had no edge: R5.1 LIVE
mean net -0.19% over 31 quantity-verified closed positions, Daily20
logistic all-20 -24.2% since 2024, grid net negative at high cost.
Removing high-volatility names helped more than better prediction.

So v1 tests one slow, low-turnover hypothesis where risk control is the
main lever and trading costs are small relative to the signal.

## Primary hypothesis (H1)

A long-only, monthly-rebalanced portfolio of SPY, QQQ, TLT and GLD that

1. holds only assets whose causal Kalman trend slope is positive,
2. weights held assets by inverse 63-session volatility,
3. scales the whole book to a 10% annual volatility target (no leverage,
   gross exposure capped at 100%, remainder in zero-return cash),

beats SPY buy-and-hold on risk-adjusted terms in the untouched holdout.

## Frozen parameters

| Item | Value |
| --- | --- |
| Universe | SPY, QQQ, TLT, GLD (adjusted daily close, yfinance) |
| Cash | zero return (conservative; no T-bill yield credited) |
| Trend model | local linear trend on log price, level noise 0, slope/observation noise ratio q = 1/lambda, lambda from cutoff period P = 252 sessions: lambda = 1 / (4 (1 - cos(2 pi / P))^2) |
| Signal | sign of filtered slope at the last session of each month |
| Volatility | 63-session sample covariance of daily log returns |
| Vol target | 10% annualised, gross cap 1.0 |
| Execution | signal at month-end close t, trade at close t+1 |
| Cost | 10 bp per unit of one-way turnover (stress: 25 bp) |
| Warm-up | data from 2005-01-01; filter and volatility need 252 sessions |
| Development | 2010-01-01 .. 2019-12-31 |
| Holdout | 2020-01-01 .. latest available close, evaluated once |

## Benchmarks (reported, not optimised against)

SPY buy-and-hold; 60/40 SPY/TLT monthly rebalanced; equal-weight
SPY/QQQ/TLT/GLD monthly rebalanced; same H1 construction but using the
classic 10-month (210-session) SMA rule instead of the Kalman slope.

## Holdout success criteria (all must hold, 10 bp cost)

1. Sharpe (rf = 0) of H1 > Sharpe of SPY buy-and-hold.
2. Max drawdown of H1 no deeper than 60% of SPY's max drawdown.
3. CAGR of H1 >= SPY CAGR - 4 percentage points.
4. Criteria 1 and 2 still hold at 25 bp cost.

Failing any criterion means H1 is rejected as specified; it must not be
re-tuned on the holdout.

## Sensitivity grid (reported in full, never used to pick a winner)

Cutoff P in {126, 252, 504}; vol target in {8%, 10%, 12%}; cost in
{10, 25} bp. Only the frozen cell above is the primary result.

## Known limitations

Four ex-ante chosen, liquid ETFs reduce but do not remove selection bias.
Adjusted Yahoo closes are research-grade, not certified. Close-to-close
execution ignores intraday slippage, KRW/USD conversion spread and
tax. Real-account fractional-order constraints are not modelled.
