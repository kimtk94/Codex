# KALMAN-X batch 3: results

- Run: GitHub Actions run 48285629854, commit 81d3149.
- Data: through 2026-12-08.
- Protocol: PROTOCOL_BATCH3.md, frozen before the run. Nothing was re-tuned afterwards.

## Verdict

| Module | Verdict | Reason |
|---|---|---|
| KX02 PLS + Kalman (target-oriented factors) | **Rejected** | OOS R² vs the historical mean is −1.9% in development and −53.9% in the holdout |
| KX06 forecast combination (equal, DMSPE) | **Rejected** | OOS R² is −1.2% in development and −21% to −23% in the holdout |

No forecaster beats the historical-mean benchmark on next-month CORE4 returns in either period.

## Pooled OOS R² vs historical mean (Clark–West one-sided p)

**Coverage:** development has 808 forecasts over 202 months, from 2010-01. The holdout has 220 forecasts over 71 months, from 2004-02 (GLD from 2005).

| Model | Dev R² | Dev CW p | Hold R² | Hold CW p |
|---|---|---|---|---|
| ridge | −4.3% | 0.08 | −4.7% | 0.69 |
| pcr3 | −1.6% | 0.10 | −23.3% | 0.91 |
| pls2 | −5.0% | 0.01 | −42.6% | 0.87 |
| **pls2k (KX02)** | −1.9% | 0.004 | −53.9% | 0.93 |
| eq (KX06) | −1.2% | 0.02 | −23.4% | 0.91 |
| dmspe (KX06) | −1.2% | 0.02 | −21.3% | 0.91 |

**Reading the development results.** The Clark–West test is significant in development for several models, but R² is still negative. This is the usual pattern when a forecast carries a weak, correctly-signed signal but too much estimation noise: CW credits the signal, while MSE penalises the noise. Under the pre-registered rule this is not a pass.

**Reading the holdout.** With only 36–70 training months and up to about 50 features, PLS and PCR overfit badly. The Kalman smoothing of the PLS scores makes this worse, not better.

## Campbell–Thompson timing (reported only)

Excess Sharpe of the equal-weight 4-asset timed portfolio:

| Period | hist | ridge | pcr3 | pls2 | pls2k | eq | dmspe |
|---|---|---|---|---|---|---|---|
| dev | 0.77 | 0.86 | 0.85 | 0.92 | 1.03 | 0.95 | 0.95 |
| hold | 0.13 | 0.29 | −0.14 | −0.19 | −0.70 | −0.30 | −0.22 |

The development-period timing gain of pls2k (1.03 vs 0.77) reverses in the holdout (−0.70 vs 0.13). That is the overfitting signature this contract was designed to catch.

## Status of the plan's six priority modules (KX01–KX06)

All six have now been tested under the 2003–2009 holdout contract, and all six were rejected:

- **Batch 1:** KX03 (covariance) and KX04 (factor momentum).
- **Batch 2:** KX05 (residual mean reversion) and KX01 (DFM).
- **Batch 3:** KX02 (PLS + Kalman) and KX06 (combination).

The simple candidate still holds on the holdout: Sharpe 0.98 vs SPY 0.29.
