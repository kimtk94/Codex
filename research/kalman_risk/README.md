# Batch10: retrospective portfolio risk intelligence

Candidate stacked on Batch09 draft PR #1389, parent b9e129ecd48dc2c7220b4c453d60cb87463f93df.
Research only; no production, broker, order, scheduling, credential,
central scope or main changes. Scientific acceptance HOLD.

## Risk allocation
Use pinned Batch02/06 simulated monthly strategy sleeves, not actual
security positions. Separate vendor snapshots. Top20 by mean excess in
past 24/36 months versus exposure-matched SPY or QQQ diagnostic. Fixed
20% maximum per sleeve, not per underlying security. Four allocations:
equal, inverse vol, minimum variance with fixed 50% diagonal shrinkage,
empirical 90% CVaR loss minimization (linear program). Fully invested
or prior-month NAV drawdown guard: halve exposure after observed 15%
drawdown, remain half until drawdown recovers to 7.5% or less. Monthly
observations only; no intramonth stop or guarantee. Cash earns zero.
Underlying cost 20/40/80bp; additional 0/20/80bp per gross traded sleeve
dollar. Exact self-financing ledger from hypothetical 100k; all initial
and monthly transactions pay overlay fee. 2 benchmarks x 3 underlying
costs x 3 source cohorts x 2 lookbacks x 4 allocators x 2 guards x 3 fees
= 864 paths, 71712 monthly rows, Jan2020-Nov2026. Equal/no-guard matched
reference per cohort, lookback and cost. Report effective sleeve count
1/HHI, which is not underlying stock diversification. CVaR uses only 24
or 36 historical observations; very small tails, no reliable risk
forecast claim. No actual security-level replay or independent test.
No new formal multiplicity claim for this exploratory risk grid.

## Risk attribution
All 8334 paths from completed Batch02,06,09, pinned exact summary and
monthly SHA256, no raw market data. Exclude partial December. Per path
annualized monthly volatility, monthly MDD, empirical fractional-mass
5/10% lower-tail ES, worst month, correlation with supplied matched
benchmark (SPY for b02/b06, ranking benchmark for b09). Four fixed
calendar-window realized-return comparisons (2018Q4, Feb-Apr 2020,
2022, Feb-Apr 2025); 33336 cells including explicit no-full-support
rows, never fill missing pre-start observations.

Retrieve official Kenneth French monthly FF5 and momentum ZIPs once,
hash responses and parsed joined coverage. Prior local availability
2017-01 to 2026-09, 117 months; actual CI may differ. Source failures
produce HOLD and no factor fits, not invented data. No forecasts use
these current-vintage returns. OLS excess return vs market, market+
size+value (from FF5, not canonical FF3), FF5+momentum; native coverage
and common Jan2022 onwards, truncated at last available factor month.
50004 fits if coverage passes. Intercept, lag3 HAC SE, R2, residual
volatility and coefficients; no significance or certified alpha claim.
33336 fixed synthetic factor shock linear components from native
six-factor exposures, not actual loss projections; no intercept, residual,
nonlinear response or transaction cost in shocks.

17 jobs: contracts, source, six optimizations, eight attribution groups,
independent aggregate. Preserve initial 48-task denominator, no new
canonical completion. Security-level switch replay, dynamic delisted
universe, independent stock prices, true forward validation and central
scope remain unresolved.
