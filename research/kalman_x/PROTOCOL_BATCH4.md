# KALMAN-X batch 4 — feature selection for next-month CORE4 return forecasts

Frozen 2026-12-09 KST, before any run. It follows batch 3, where every model had a negative OOS R² and the holdout showed severe overfitting (about 50 features on 36–70 training months).

## Unchanged from batch 3

These are the same as in PROTOCOL_BATCH3.md:

- the task: 21-session log return from close d+1 to close d+22 for SPY, QQQ, TLT and GLD, at month-ends;
- the expanding window, using only labels matured by d, with at least 36 samples;
- the feature definitions;
- the per-fit missing-feature rule;
- train-only standardisation;
- the `hist` benchmark;
- the dev/holdout split (dev = forecasts dated 2010-01 onward; holdout = forecasts dated 2003-07 to 2009-12);
- the Clark–West block bootstrap;
- the Campbell–Thompson timing report.

## Selection methods (4 forecasters, all selection inside each training window)

| ID | Method |
|---|---|
| `econ5` | Fixed economic set, chosen before seeing any data: curve (^TNX − ^IRX), credit (HYG/IEF 63-session return), VIX ratio (log VIX20/VIX252), 12-month momentum of the target asset itself, 63-session change in ^TNX. Fit by OLS. Before HYG exists (2007), the credit feature is absent under the missing-feature rule. |
| `enet` | Elastic Net on all features, l1_ratio = 0.5. Alpha comes from {1e-4, 3e-4, 1e-3, 3e-3, 1e-2, 3e-2, 1e-1} (the largest gives the intercept-only model for monthly-return scales, so "select nothing" is always available) by fitting on all but the last 24 training rows and scoring on those 24. It is then refit on all training rows. If every coefficient is 0, the forecast is the training mean. |
| `uni` | Rapach–Strauss–Zhou combination: for each available feature j, an OLS of y on x_j alone; the forecast is the equal-weight mean of the univariate forecasts. |
| `uni_ct` | The same with the Campbell–Thompson restriction: each univariate forecast is floored at 0 before averaging. |

## Pass rule

A method passes if it has pooled OOS R² > 0 vs `hist` and a Clark–West one-sided p < 0.025 in both periods. The 0.025 threshold is Bonferroni 0.10 / 4 across the four methods.

If anything passes, it is also reported against the batch-3 `ridge`, for comparison only.

The number of selected features per fit (enet) is reported. Nothing is re-tuned after the run.
