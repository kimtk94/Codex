# Candidate robustness study + paper weights (frozen 2026-12-09 KST, before the run)

Candidate (unchanged since the zoo study): 1/3 Kalman-252 trend book on CORE4 (SPY QQQ TLT GLD,
10% vol target, gross <= 1) + 1/3 market macro vote (curve ^TNX−^IRX > 0; HYG/IEF log ratio above
its 200-day mean; VIX 20-day mean below 252-day mean; SPY share = votes/3, rest IEF)
+ 1/3 inverse-vol (63-day) risk parity on CORE4. Monthly decision at the close, trade next close,
cost on turnover, cash earns lagged ^IRX. Free data (yfinance) only. Research only: no orders,
broker, gateway, Neon, Vercel, Drive or LIVE.

## Variants (one parameter changed at a time from the base)

| family | values |
|---|---|
| trend cutoff P | 126, 189, 378, 504 |
| trend vol target | 8%, 12% |
| risk-parity vol window | 21, 126, 252 |
| macro credit MA | 100, 300 |
| macro VIX windows | 10/126, 60/504 |
| blend weights (trend, macro, rp) | .5/.25/.25, .25/.5/.25, .25/.25/.5 |
| leave one out (equal halves) | no trend, no macro, no rp |
| bond leg | IEF instead of TLT in CORE4 |
| decision timing | 5, 10, 15 trading days before month-end |
| execution delay | one extra day (decide d, trade d+2) |
| cost | 0, 25, 50 bp (base 10) |

## Other measures

- Rolling 36-month Sharpe vs SPY: share of windows where the candidate is higher, and the minimum.
- Stationary block bootstrap (mean block 6 months, 5,000 draws) 90% CI of:
  - the candidate's annualised Sharpe;
  - its Sharpe minus SPY's;
  - its Sharpe minus 60/40 (SPY/IEF).
- Calendar-year returns vs SPY.

## Pass criteria (all must hold; reported either way, nothing re-tuned)

1. At least 80% of one-at-a-time variants have a Sharpe ≥ 0.90 and above SPY's.
2. At 50 bp, Sharpe is above SPY's.
3. With the extra-day delay, Sharpe is ≥ 90% of the base.
4. Across timing offsets (0, 5, 10, 15 days), the Sharpe range is ≤ 0.15.
5. Every leave-one-out variant has a Sharpe ≥ 0.90.

The bootstrap CI is reported as information. A lower bound ≤ 0 means "not statistically separable from SPY".

## Paper weights

Two sets of target weights are reported, with no orders placed:

- **Latest complete month-end decision:** each component's weights and the blend.
- **Preview at the latest close:** what the decision would be if the month ended today.
