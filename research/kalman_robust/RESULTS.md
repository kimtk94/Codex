# Candidate robustness + paper weights (run 48193697444, data to 2026-12-08)

## Verdict: all five pre-registered criteria pass. The edge over SPY is small and statistically borderline.

### Criteria

| # | criterion | result | pass |
|---|---|---|---|
| 1 | ≥80% of 22 one-at-a-time variants have Sharpe ≥ 0.90 and > SPY (0.835) | 22/22 (range 0.99–1.11) | yes |
| 2 | Sharpe at 50 bp > SPY | 1.00 | yes |
| 3 | Extra-day delay keeps ≥ 90% of Sharpe | 1.07 / 1.09 = 98% | yes |
| 4 | Timing-offset Sharpe range ≤ 0.15 | 0.098 (1.09 → 0.99) | yes |
| 5 | Each leave-one-out Sharpe ≥ 0.90 | no trend 1.04, no macro 1.11, no risk parity 1.03 | yes |

### Base vs SPY, 10 bp

| | CAGR | Sharpe | Max DD |
|---|---|---|---|
| Candidate | 10.2% | 1.09 | −18.8% |
| SPY | 13.7% | 0.84 | −33.7% |

### Warnings, reported as found

**Bootstrap 90% confidence intervals** (stationary bootstrap, 6-month mean block)

| quantity | 90% CI |
|---|---|
| Candidate Sharpe | 0.85 to 1.68 |
| Sharpe − SPY | 0.00 to 0.51 |
| Sharpe − 60/40 | −0.04 to 0.33 |

- The interval against SPY only just touches zero.
- The candidate cannot be separated from a plain 60/40 portfolio.

**Timing luck**
- Deciding 10 or 15 sessions before month-end drops the 2020–26 Sharpe from 0.94 to 0.79 and 0.75.
- It still passes criterion 4.

**The macro leg adds little**
- Dropping it gives a Sharpe of 1.11 and a max DD of −16.5%, both slightly better than the base.
- The protocol fixes the candidate, so it was not changed.
- This should be considered before any real use.

**Rolling 36-month Sharpe**
- The candidate is above SPY in 76% of windows.
- Its lowest value is 0.44, in the window ending 2023-09.
- The latest values are 1.53 for the candidate and 1.50 for SPY.

**Lagging in strong equity years**
- The candidate trails SPY in 2012, 2013, 2019, 2021, 2023, 2024 and 2026 YTD (+0.7% vs +8.3%).
- It leads in 2011, 2018 and 2022 (−15.0% vs −18.2%).

## Paper target weights (no orders; research only)

### Decided at the 2026-11-30 close, traded at the 2026-12-01 close

| | Weight |
|---|---|
| SPY | 35.8% |
| QQQ | 5.1% |
| TLT | 14.2% |
| IEF | 22.2% |
| GLD | 6.1% |
| T-bill | 16.6% |

- **Trend leg:** SPY only. QQQ, TLT and GLD slopes are ≤ 0.
- **Macro leg:** 1 of 3 votes on. The curve is on; credit and VIX are off.
- **Risk-parity leg:** SPY 24%, QQQ 15%, TLT 43%, GLD 18%.

### Preview if the month ended at the 2026-12-08 close

| | Weight |
|---|---|
| SPY | 19.2% |
| QQQ | 5.1% |
| TLT | 13.7% |
| IEF | 22.2% |
| GLD | 6.4% |
| T-bill | 33.3% |

The SPY trend slope has also turned non-positive, so the trend leg would sit entirely in cash.
