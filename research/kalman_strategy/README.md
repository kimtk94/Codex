# KALMAN Batch03: strategy, calibration and multiplicity candidate

Stacked on Batch02 PR #1374, pinned parent 023cab0086ead54b856e8783c612b4afbae2c0a8.
Research-only candidate; no central registry activation, main writes, live
orders, credentials, broker/gateway, Drive/Neon or scheduling changes.
Scientific acceptance remains HOLD. No raw vendor data or individual
prediction/trade rows uploaded.

## Fixed model grid
2010-2026 input and 2017-2026 walk-forward evaluation (2026 partial).
19 fixed ex-post selected names, IONQ excluded; not a historical universe.
Retrospectively adjusted vendor data, not independently certified or vintage.
Every model uses the same newly collected hashed snapshot within this run;
not asserted byte-identical to previous batches.
4 horizons (1/4/10/20) x 4 nested feature families x 4 model types
(Logistic, Ridge, HistGradientBoosting, RandomForest) x 2 trailing windows
(3/7 calendar years, including one held-out calibration year) = 128 models,
1,280 annual folds, 1,152 threshold/cost selection cells.
Thresholds .50/.55/.60 and roundtrip costs 20/40/80bp. 1,280 reliability
bins plus regime diagnostics. Fixed hyperparameters, no selection by OOS.
Pooled panel, common support across feature families. All ranks computed
before future-outcome filtering. Only labels with matured exit dates used
in training/calibration; all scaling fitted in training; Platt calibration
on prior-year disjoint data; primary model not refit after calibration.
Test probabilities predict positive net return at 20bp, not cost-specific
win probabilities. Expected net return approximates conditional gain/loss
means on calibration labels. Signal-based trade samples are conservatively
nonoverlapping within each symbol, but not cash-constrained and not
independent across symbols. No investment conclusions from selection means.

Feature families: original causal price/context; fixed prior-session
SPY trend and VIX regime; lagged tradable cross-asset proxies; same-close
cross-sectional ranks and breadth. Macro proxies are not direct point-in-time
economic indicators. Regime rule is not HMM; no direct valuation/quality
factors until filing vintage and issuer identity verified.

## Data availability audit
12 FRED series and 3 academic daily factor datasets, parsed date coverage,
response hashes and format status only; not used as OOS predictors.
FRED/ALFRED vintage ledger, release timestamps and SEC filings remain HOLD.
No provider-restriction bypass. Format failure is recorded, not imputed.

## Multiple comparison audit
Use immutable completed Batch02 artifact (run 47813844968), verify exact
summary hash, 2,016 monthly excess paths for each of two exposure-matched
frictionless benchmarks, 119 complete months. Joint centered circular
block bootstrap with 1/3/6-month blocks, 2,000 shared draws, max standardized
mean adjusted one-sided p-values. Six separate sensitivity families =
12,096 cells. Constant-variance-zero paths marked unevaluable. Report all
six results, including robust intersection; no selecting smallest p-value.
This is an approximate retrospective multiplicity diagnostic under
stationarity/block assumptions, not formal Deflated Sharpe Ratio,
not independent forward validation and not proof of alpha.

10 CI jobs: contracts, one shared-source model run with four workers,
one data-availability audit, six independent matrix multiplicity jobs,
and aggregate grid/provenance validation. All results remain scientific HOLD.
