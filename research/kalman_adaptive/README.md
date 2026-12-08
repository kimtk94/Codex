# Batch08: adaptive states, distribution and cross-batch research

Research-only candidate stacked on Batch07 PR #1385, pinned parent
894a77d3b2e36fb3a936e1e6d387dd35b8fa7c22. No dependency on Batch07 output
completion. No canonical scope activation, live orders or signals, broker,
main, production writer, credentials, schedules or shared data changes.
All scientific acceptance remains HOLD. No raw prices or forecasts uploaded.

## Adaptive model grid
2010-2026 data; 2017-2026 evaluation with partial 2026. Fixed 19
ex-post surviving candidates, IONQ excluded. Four horizons 1/4/10/20,
two training windows 3/7 years including separate prior-year calibration,
four feature masks: original nine price variables; add causal adaptive
Kalman slope and standardized innovation; add two-state HMM high-vol
posterior; add both. Two fixed regression estimators (Ridge and histogram
gradient) and equal-weight ensemble, 96 model cells (64 fitted estimator
configurations and 32 ensembles), 960 annual evaluations, 480 quantile
diagnostics, 192 regime diagnostics. Target stock return minus prior
60-day beta times SPY same-interval return. Not hedged PnL or certified
risk-adjusted alpha. One shared daily data snapshot and common feature
support; HMM warmup means 2010-2011 rows unavailable in common mask.
All inputs historical as observed in current vendor archive, not vintage.

Kalman local-linear log-price model with bounded EWMA adaptation of
measurement and process variance after each observation; reset on missing
price; parameters fixed before run. HMM two diagonal Gaussian emissions,
fixed ten EM iterations on previous two calendar years of SPY daily returns
and log trailing volatility; standardize only training, refit every year
2012-2026, filter forward into evaluation, never smooth test observations.
High-vol state defined by emission mean logvol. This is not verified true
market regime. No convergence or optimal model claim. Split by filtered
probability >=.5 for reporting, not optimized thresholds.

Predict mean; calibration-year empirical residual quantiles 5/25/50/75/95
percentiles around bias-corrected point prediction. Quantile intervals
noncrossing but constant residual width within a model/year, not fully
conditional density. Pinball, empirical coverage, width, MSE vs prior mean
and daily rank IC. Every training/calibration label must mature before
subsequent fold; inference needs only available features, not future labels.
No trading rule or model selected on OOS results.

## Negative control
Fixed nonoverlapping anchors; top3 forecast > 20/80bp; 192 conditions.
200 seeded uniform random rankings per anchor on identical candidate
support, without replacement, match actual selected count (including zero)
and same costs. 38,400 model-control scenario/draw pairs, common draws
within horizon, not independent statistical tests. Arithmetic relative
mean over intended slots, not a cash ledger. Descriptive random reference
distribution only; fraction random at least observed is not a formal
adjusted p-value. Reject unresolved selected or control outcomes.

## Cross-batch quality
Pin exact summary and monthly hashes from successful Batch02 (2016 paths)
and Batch06 (3456 paths). Common 119 full months, Jan 2017-Nov 2026.
Six joint families: SPY/QQQ x 1/3/6-month blocks, 2000 shared bootstrap
resamples per family, centered max standardized mean monthly excess.
32832 diagnostic cells over 5472 unique batch-prefixed paths. Distinct
vendor snapshots and differing historical simulations; no common-price
replay and not all historical experiments included. Retrospective
multiplicity sensitivity only, no new independent holdout.

Dynamic selection diagnostics: separately Batch02, Batch06 and pooled;
2 benchmarks, 3 costs, 24/36 past months, mean/risk-scaled excess ranking,
top1/5/20, next year 2020-2026 (2026 Jan-Nov): 1512 rows. Rank using only
preceding monthly data; report mean selected vs all evaluable paths in
following year. No dynamic cash ledger, switching cost, strategy execution,
or path splicing. Matrix pairs block1/cost20, block3/cost40, block6/cost80
merely package two independent studies; joint max statistic always covers
all three cost levels. No assumed relationship between block and cost.

Nine CI jobs (contracts, four-process adaptive study, six cross-batch
matrix jobs and independent aggregate). Initial 48-task denominator
unchanged. Stock-price certification, survivorship-free universe,
prospective evidence and central scope registration remain unresolved.
