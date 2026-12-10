# KALMAN-X batch 3 — KX02 target-oriented factors, KX06 forecast combination

Frozen 2026-12-09 KST, before any run.

- **Data:** free, market-priced data only (yfinance ETFs plus ^IRX, ^TNX, ^VIX). This is grade A point-in-time, with no revision or release lag.
- **Holdout contract:** same as batches 1–2. Development is forecasts dated 2010-01 onward; holdout is forecasts dated 2003-07 to 2009-12.
- **Scope:** research only. No orders or live systems.

## Prediction task

**Forecast dates:** every month-end d with at least 252 prior sessions.

**Targets:** for each of SPY, QQQ, TLT and GLD, the 21-session log return from close d+1 to close d+22. This matches the t+1 execution used throughout. The label matures at d+22.

**Training:** at forecast date d, a model uses only samples whose label matured on or before d, on an expanding window. It needs at least 36 matured monthly samples.

**Features at d** (all from data up to and including d):

| Block | Features |
|---|---|
| B1 momentum | 21, 63 and 252-session log returns of the 14 broad ETFs |
| B2 rates, credit and volatility | ^TNX level and 63-session change; ^IRX level and 63-session change; curve ^TNX − ^IRX; ^VIX level; log(VIX 20d mean / VIX 252d mean); HYG/IEF 63-session log return |
| B3 realised risk | 63-session realised volatility of SPY, QQQ, TLT and GLD |

**Feature selection:** at each fit, only features with no missing values in every training row and at d are used. Their scaling uses training-row means and standard deviations only.

## Models

All models are refit at every forecast date, for each target asset separately.

| ID | Model |
|---|---|
| `hist` | Expanding historical mean of matured labels (the benchmark) |
| `ridge` | Ridge regression; alpha chosen from {1, 10, 100, 1000} by fitting on all but the last 24 training rows and scoring on those 24 |
| `pcr3` | 3 principal components of the training features, then OLS |
| `pls2` | PLS with 2 components (sklearn PLSRegression, scale=False on train-standardised data) |
| `pls2k` | **Primary KX02 model.** PLS2 scores for every month-end up to d, each smoothed by a causal local-level Kalman filter (q/r = 0.1, fixed), then OLS of matured labels on the filtered scores |
| `eq` | KX06: equal-weight mean of ridge, pcr3, pls2 and pls2k |
| `dmspe` | KX06: Rapach–Strauss–Zhou discounted-MSPE combination of the same four models, θ = 0.9. Weights use only forecast errors whose labels matured by d; equal weights until each model has 12 matured errors |

## Evaluation (per period, pooled over the 4 assets)

- **OOS R² vs `hist`** = 1 − Σ(y − ŷ)² / Σ(y − ȳ_hist)².
- **Clark–West statistic:** per-month mean across assets of (y − ȳ)² − [(y − ŷ)² − (ȳ − ŷ)²]. The p-value is a one-sided block bootstrap (block 6, 5000 draws) for a mean above 0.
- **Reported only, not in the pass rule:** a Campbell–Thompson timing exercise. Each asset gets weight w = clip(ŷ / (3·σ̂²), 0, 1.5), where σ̂² is the trailing 252-session variance × 21. The rest is held in T-bill. We report the Sharpe of the equal-weight 4-asset portfolio of these timed positions.

## Pass rule

**KX02 passes** if `pls2k`:
- has pooled OOS R² > 0 and Clark–West p < 0.10 in both periods, and
- has pooled OOS R² at least as high as `ridge`'s in the development period.

**KX06 passes** if `dmspe` or `eq`:
- has pooled OOS R² > 0 and Clark–West p < 0.10 in both periods, and
- beats the best single model's development OOS R².

**Multiple testing:** 6 forecasters are tested against `hist`, and all are reported.

## Known limitation

The holdout effectively starts around 2004. With data from 2000 and 252 sessions for features, plus 36 matured samples, the first forecasts come only then. The exact coverage is reported.
