# KALMAN Trend v2 — point-in-time walk-forward protocol

Frozen 2026-12-08 KST before the real-data v2 run. Owner instruction: use
historical data, but at every analysis point use no data from after that
point. Research only; no broker, gateway, Neon, Vercel, Drive or LIVE.

## Honest disclosure

The v1 holdout (2020-2026) was already viewed. The v2 candidate set below
was written after that, so researcher knowledge of 2020-2026 is not zero.
The walk-forward guarantees the *algorithm* never uses future data; it
cannot erase what the researcher has seen. The candidate set is kept small
and generic (no new idea tuned to 2022) to limit this bias.

## Dataset (built each run by `data.py`, never committed)

- 13 ETFs, adjusted daily closes (yfinance): SPY QQQ TLT GLD IWM EFA EEM IEF
  SHY LQD HYG DBC VNQ, from 2004-01-01 on the SPY session calendar.
- Cash: 13-week T-bill discount yield (^IRX), yield at close t-1 credited
  on day t (known in advance, never revised).
- QC: non-positive prices fail the run; session gaps and |log return| > 25%
  are reported; per-series SHA-256 recorded to detect vendor revisions.
- An asset is eligible only after 252 observed sessions (late listings
  such as HYG/DBC cannot enter early).

## Candidates (24, fixed)

Signal {Kalman slope P=126, P=252, P=504, SMA 210} x vol target {8%,10%,12%}
x universe {core4 = SPY/QQQ/TLT/GLD, ext13 = all 13}. Same construction as
v1 otherwise: positive-trend assets, inverse 63-session vol weights, vol
target, gross cap 1.0, monthly decision, trade next close, uninvested
weight earns T-bill.

## Point-in-time selection rule (H2)

At the first session of each year Y = 2010..2026:
1. Truncate all data at the last session of Y-1.
2. Backtest each candidate on the truncated data with the run's cost.
3. Score = Sharpe of daily net returns over Y-5..Y-1 (>= 2 years required).
4. Select the highest score (ties broken alphabetically).
5. During Y, each month-end decision uses data truncated at that date.

Tests prove that changing prices after a date cannot change any decision
or selection before that date.

## Success criteria (stitched OOS 2010-2026, all required)

Same as v1: Sharpe > SPY; max drawdown within 60% of SPY's; CAGR >= SPY
CAGR - 4 pp; Sharpe and drawdown criteria still hold at 25 bp cost.
Sub-periods 2010-2019 and 2020-2026 are reported, not used for pass/fail.

Benchmarks: SPY buy-and-hold, 60/40 SPY/TLT, equal-weight core4, v1 fixed
parameters with T-bill cash.
