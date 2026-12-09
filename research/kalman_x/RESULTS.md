# KALMAN-X batch 1 results

Run 48201831027 is the final run, after the ERC fix. The first run was 48201578057. Data runs to 2026-12-07.

## Verdicts (rules fixed in PROTOCOL.md)

| item | result |
|---|---|
| KX03: does any covariance model beat Ledoit–Wolf in both periods? | **No.** No model meets all of the NLL improvement, bootstrap p<0.10 and GMV-volatility conditions in both periods. |
| Replace the risk-parity leg with an ERC leg (candidate_erc) | **Not adopted.** Sharpe is 1.10 vs 1.09 in development but 0.97 vs 0.98 in the holdout. |
| KX04: factor momentum with a Kalman trend | **Rejected.** Sharpe 0.31 (dev) and 0.46 (holdout), below the asset-level Kalman trend book (0.77 / 1.19); bootstrap p=0.67. |
| **The candidate on the 2003–2009 holdout, its first evaluation there** | **Holds up.** Sharpe 0.98 vs SPY 0.29; max DD −16.5% vs −55.2%; 2008 return −4.0% vs −36.8%. |

## KX03 detail (mean daily NLL difference vs LW; negative is better)

| model | dev diff | dev p | dev months better | hold diff | hold p | hold months better | GMV vol dev / hold |
|---|---|---|---|---|---|---|---|
| sample | +0.062 | 0.575 | 88% | +0.561 | 0.715 | 82% | 0.93% / 1.92% |
| ewma | +5.363 | 0.761 | 65% | +2.786 | 0.840 | 42% | 1.03% / 1.89% |
| lw | +0.000 | – | 0% | +0.000 | – | 0% | 2.08% / 3.28% |
| factor_diag | +3.420 | 0.921 | 48% | +1.915 | 0.900 | 45% | 1.10% / 2.24% |
| factor_lw | -0.583 | 0.379 | 92% | +0.202 | 0.648 | 82% | 0.92% / 1.93% |
| blend | -0.520 | 0.000 | 96% | -0.103 | 0.388 | 90% | 1.69% / 2.83% |

### Reading the table

**blend (½ LW + ½ factor-LW) is the most consistent model.**
- It beats LW in 96% of development months (p = 0.0002) and 90% of holdout months.
- Its holdout p is 0.39, because a few bad months dominate the mean.
- factor_lw shows the same pattern: better in most months, but heavier losses in a few. This matches the synthetic finding that factor models break when the factor structure rotates.

**LW (shrinkage toward a scaled identity) gives the *highest* GMV volatility.**
- The universe mixes SHY-like low-vol assets with equities, and identity-target shrinkage distorts the minimum-variance solution.
- So the GMV condition was easy to beat. The NLL bootstrap condition is the one that failed.

**ERC volatility on CORE4 is about 9.5% for every model.**
- In a 4-asset long-only ERC, the covariance estimate barely matters.

**ERC bug in the first run, now fixed.**
- The first run's fixed-point ERC returned negative weights under negative correlation.
- In that run, candidate_erc showed Sharpe 0.95 / 0.73. Those numbers are invalid.
- The fix is disclosed in PROTOCOL.md.

## Strategies (10 bp)

| strategy | period | CAGR | vol | Sharpe | max DD | turnover |
|---|---|---|---|---|---|---|
| candidate | dev | 10.2% | 9.3% | 1.09 | -18.8% | 2.2 |
| candidate | hold | 9.0% | 9.3% | 0.98 | -16.5% | 1.9 |
| candidate_erc | dev | 10.0% | 9.0% | 1.10 | -18.9% | 2.0 |
| candidate_erc | hold | 8.6% | 8.9% | 0.97 | -15.9% | 1.8 |
| spy | dev | 13.7% | 17.1% | 0.83 | -33.7% | 0.0 |
| spy | hold | 4.1% | 21.8% | 0.29 | -55.2% | 0.0 |
| trend_kalman252_ext13 | dev | 4.1% | 5.5% | 0.77 | -11.3% | 3.4 |
| trend_kalman252_ext13 | hold | 5.9% | 4.9% | 1.19 | -7.2% | 3.5 |
| fm12 | dev | 4.5% | 11.5% | 0.44 | -35.7% | 4.5 |
| fm12 | hold | 5.3% | 9.4% | 0.59 | -13.4% | 4.3 |
| fmk | dev | 2.9% | 11.3% | 0.31 | -33.8% | 5.9 |
| fmk | hold | 4.0% | 9.6% | 0.46 | -11.1% | 6.8 |

## Caveats on the holdout

**2008:** the candidate returned -4.0% vs SPY -36.8%. Its max DD from 2007-06 to 2009-12 was -16.5%.

**The universe was smaller.**
- GLD is eligible only from 2005-11.
- HYG has too little history until 2008, so the credit vote defaults to "on" until then.
- The early holdout candidate is effectively SPY / QQQ / TLT, plus IEF in the macro leg.

**Selection bias remains.**
- Trend-following is well known to have done well in 2008, so choosing a trend-based design is not fully independent of this period.
- The holdout was never used to tune anything, but this "reputation" bias cannot be removed.

**One holdout, one regime.**
- 78 months dominated by one crisis.
- It supports "defensive in crashes". It is not proof of superior long-run returns.

**KX04 limits.**
- Shorts are assumed to carry no borrow cost.
- Factor portfolios are long/short ETF mixes with turnover of 6–7 per year.
- Both make the factor-momentum result optimistic, and it still failed.
