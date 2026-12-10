# KALMAN-X batch 4: feature selection results

- Run: GitHub Actions run 48293921921, commit 5c3569f.
- Data: through 2026-12-08.
- Protocol: PROTOCOL_BATCH4.md, frozen before the run.

## Verdict: no method passes

The pass rule is OOS R² > 0 and Clark–West p < 0.025 in both periods.

| Method | Dev R² | Dev CW p | Hold R² | Hold CW p | Pass |
|---|---|---|---|---|---|
| econ5 (fixed economic set) | −0.65% | 0.027 | −21.0% | 0.77 | no |
| enet (Elastic Net) | −4.2% | 0.26 | −6.0% | 0.80 | no |
| uni (univariate combination) | +0.43% | 0.047 | −3.6% | 0.88 | no |
| **uni_ct (univariate + CT floor)** | **+0.88%** | **0.007** | **−0.15%** | **0.13** | no (closest) |

Coverage is the same as batch 3: 808 development forecasts (202 months) and 220 holdout forecasts (71 months, from 2004-02).

**Elastic Net selection.** The model kept 4.2 features on average in development, with nothing selected in 39% of fits. In the holdout it kept 0.9, with nothing selected in 68% of fits. Even so, its forecasts were worse than the mean.

## Campbell–Thompson timing (reported only)

Excess Sharpe:

| | hist | econ5 | enet | uni | uni_ct |
|---|---|---|---|---|---|
| dev | 0.77 | 0.82 | 0.70 | 0.84 | 0.88 |
| hold | 0.13 | −0.12 | −0.12 | 0.08 | 0.10 |

## Reading

- **Selection did reduce overfitting.** The holdout R² went from −54% (batch 3 PLS+Kalman) to −0.15% (uni_ct).
- **There is still no usable signal.** The best method, univariate combination with the CT floor, reproduces the literature's small positive development R² (+0.9%). In the holdout it is indistinguishable from the historical mean, and its timing Sharpe there is below the mean benchmark's.
- **Conclusion.** With these free, market-priced features, next-month CORE4 return prediction does not beat the historical mean robustly. Return forecasting is closed for this feature set. The candidate strategy, which does not depend on return forecasts, stays as is.
