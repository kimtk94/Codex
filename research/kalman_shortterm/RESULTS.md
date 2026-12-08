# KALMAN Short-term v1 — results (2026-12-08 KST)

CI run [48082584765](https://github.com/kimtk94/Codex/actions/runs/48082584765), both experiments, 4/4 offline tests.

## A. Sector ETFs, 2010-2026 (882 weeks, top 3)

| Model | Mean IC | IC t | Excess/yr 10bp | Excess/yr 25bp | Turnover/wk |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Primary (Ridge+HGB)** | 0.001 | 0.04 | -5.0% | -11.6% | 85% |
| Ridge | 0.003 | 0.23 | -3.2% | -8.8% | 72% |
| HGB | 0.007 | 0.56 | -4.9% | -13.0% | 104% |
| 12-1 momentum | 0.013 | 0.84 | +0.4% | -1.3% | 23% |
| 5-day reversal | 0.001 | 0.06 | -7.4% | -18.0% | 136% |

Benchmark equal-weight sectors: CAGR 13.2%, Sharpe 0.84.

## B. PIT S&P 500 stocks, 2019-2026-08 (400 weeks, top 50, ~410 eligible)

| Model | Mean IC | IC t | Excess/yr 10bp | Excess/yr 25bp | Turnover/wk |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Primary (Ridge+HGB)** | -0.000 | -0.03 | -4.7% | -13.2% | 110% |
| Ridge | -0.002 | -0.18 | -3.5% | -11.4% | 101% |
| HGB | 0.001 | 0.18 | -3.4% | -11.8% | 108% |
| 12-1 momentum | 0.012 | 0.95 | +3.0% | +0.8% | 28% |
| 5-day reversal | 0.007 | 0.72 | -4.2% | -17.3% | 168% |

Benchmark equal-weight eligible members: CAGR 14.3%, Sharpe 0.78 (survivor
-biased upward; 76 suspect tickers excluded).

## Verdict: **both experiments REJECTED** on all three criteria

The ML models found no ranking skill (IC indistinguishable from zero) and
their weekly turnover cost 5-13% a year. Only slow 12-1 momentum stayed
near or slightly above the benchmark, and it was not statistically
significant (t < 1). This matches the earlier R5.1 LIVE and Daily20
outcomes: next-week relative returns are not predictable from daily
price features on free data well enough to pay trading costs.
