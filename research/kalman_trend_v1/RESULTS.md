# KALMAN Trend v1 — results (2026-12-08 KST)

Data: yfinance adjusted closes SPY/QQQ/TLT/GLD, 2005-01-03 .. 2026-12-07,
5,517 sessions. Dev run [48073950595](https://github.com/kimtk94/Codex/actions/runs/48073950595),
holdout run [48074180366](https://github.com/kimtk94/Codex/actions/runs/48074180366)
(frozen parameters unchanged between the two runs). 8/8 offline tests pass.

## Primary H1 (cutoff 252, vol target 10%, 10 bp)

| Period | Strategy | CAGR | Vol | Sharpe | Max DD |
| --- | --- | ---: | ---: | ---: | ---: |
| Dev 2010-2019 | **H1** | 9.7% | 9.0% | 1.07 | -13.5% |
| | SPY buy & hold | 13.5% | 14.7% | 0.93 | -19.4% |
| | 60/40 SPY/TLT | 11.7% | 7.7% | 1.47 | -10.7% |
| | Equal weight 4 | 11.1% | 8.2% | 1.33 | -9.0% |
| | SMA210 same construction | 7.6% | 9.1% | 0.85 | -17.1% |
| Holdout 2020-2026 | **H1** | 9.3% | 10.7% | 0.88 | -15.6% |
| | H1 at 25 bp | 8.8% | 10.7% | 0.84 | -15.7% |
| | SPY buy & hold | 13.9% | 20.1% | 0.75 | -33.7% |
| | 60/40 SPY/TLT | 6.8% | 13.0% | 0.57 | -27.6% |
| | Equal weight 4 | 10.8% | 13.4% | 0.84 | -25.5% |
| | SMA210 same construction | 7.5% | 10.6% | 0.74 | -16.5% |

Turnover about 2.8-2.9 per year; costs 10 -> 25 bp cut CAGR by ~0.5 pp.

## Pre-registered holdout criteria

| Criterion | Result |
| --- | --- |
| Sharpe > SPY | PASS (0.88 vs 0.75) |
| Max DD within 60% of SPY | PASS (15.6% vs 33.7%, 46%) |
| CAGR >= SPY - 4 pp | **FAIL** (9.3% vs 9.9% required) |
| 25 bp: Sharpe > SPY | PASS |
| 25 bp: Max DD within 60% of SPY | PASS |

**H1 as specified is REJECTED** (misses the return floor by 0.7 pp).
It roughly halved drawdown and improved Sharpe, but gave up 4.6 pp CAGR
versus SPY. Per protocol, parameters are not re-tuned on the holdout.

## Observations (not selection)

- The Kalman slope beat the SMA210 rule in both periods under the same
  construction (Sharpe 1.07 vs 0.85 dev, 0.88 vs 0.74 holdout).
- In dev, static equal-weight and 60/40 beat H1; in the 2022 stock-bond
  joint drawdown, the trend filter is what protected the book.
- Average gross exposure was 75% in the holdout: zero-return cash is a
  real drag that a T-bill sleeve would partly recover (not tested here).
- Sensitivity cells are reported in the CI report; they were viewed after
  the holdout and therefore cannot be used to pick a new champion.

No broker, gateway, Neon, Vercel, Drive or LIVE access occurred.
