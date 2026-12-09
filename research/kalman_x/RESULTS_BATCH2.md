# KALMAN-X batch 2: results

- Run: GitHub Actions run 48203002506, commit 7ea741d.
- Data: through 2026-12-07.
- Protocol: PROTOCOL_BATCH2.md, frozen before the run. Nothing was re-tuned afterwards.

## Verdict

| Module | Verdict | Reason |
|---|---|---|
| KX05 sector residual mean reversion | **Rejected** | Excess Sharpe is negative in both periods, even at 10 bp |
| KX01 DFM covariance | **Rejected** | NLL is worse than `lw` in both periods (p = 0.83 / 0.89) |

The candidate (trend + macro + risk parity, 1/3 each) is unchanged.

## KX05

The signal was valid on 99.9% of sector-days, and there were 3.6 open positions on average. Turnover was about 30× a year.

| | CAGR | Vol | Sharpe (raw) | Excess Sharpe | Max DD |
|---|---|---|---|---|---|
| dev, 10 bp | −1.1% | 3.3% | −0.33 | −0.79 | −23.6% |
| hold, 10 bp | −1.4% | 3.5% | −0.38 | −1.06 | −9.8% |
| dev, 25 bp | −5.5% | 3.3% | −1.68 | −2.14 | −62.2% |
| hold, 25 bp | −6.0% | 3.5% | −1.73 | −2.41 | −33.2% |

**80% candidate + 20% KX05**, monthly rebalanced, 10 bp:

| | Blend Sharpe | Candidate Sharpe | Blend max DD | Candidate max DD |
|---|---|---|---|---|
| dev | 1.05 | 1.09 | −15.3% | −18.8% |
| hold | 0.93 | 0.98 | −13.7% | −16.5% |

The blend's lower drawdown comes only from holding 20% in a near-cash sleeve. It does not add return.

**Notes**
- Correlation with SPY is 0.06 (dev) and 0.10 (hold).
- With a 60-day window and an intercept, the cumulative residual is a Brownian bridge. Its AR(1) fit almost always shows a half-life under 30 days, so the validity filter screens out almost nothing (99.9% of sector-days pass). This is a known weakness of the single-factor Avellaneda–Lee construction on 9 broad sectors.

## KX01

There were 23 yearly fits; 2003 was skipped because only 4 assets were available. Two fits failed: 2004 and 2023, both with a convergence warning, so the fail rate was 8.7% and both years fell back to `lw`.

| | Months | Paired NLL vs lw | p | Months better than lw | Paired NLL vs factor_lw | GMV vol: DFM / lw / factor_lw |
|---|---|---|---|---|---|---|
| dev | 202 | +2.93 | 0.83 | 55% | +3.34 | 1.22% / 1.91% / 0.90% |
| hold | 72 | +8.44 | 0.89 | 32% | +8.22 | 1.57% / 2.85% / 1.41% |

In development, the DFM wins slightly more often than `lw` month by month, but its average NLL is much worse. A few stress months dominate the average: a 2-factor model with a diagonal H, frozen for a year, understates tail co-movement. GMV volatility is lower than with `lw`, but batch-1's `factor_lw` is lower still. The DFM adds nothing over the simpler factor model.

## Summary across KALMAN-X batches 1–2

- **Batch 1:** KX03 (covariance shrinkage/factor), KX04 (factor momentum) and the candidate's ERC variant were rejected.
- **Batch 2:** KX05 (residual mean reversion) and KX01 (DFM) were rejected.
- **Holdout:** the simple candidate holds on 2003–2009 (Sharpe 0.98 vs SPY 0.29; 2008 −4.0% vs −36.8%).
