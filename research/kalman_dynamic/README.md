# Batch09: dynamic allocation over simulated monthly strategy sleeves

Research-only candidate on Batch08 draft PR #1387, pinned parent
3a384cc9e5a713fed3dc408969ef1c444f503374. No main or canonical registry
change, live signals, orders, broker, scheduling, production writer,
credential or shared source changes. Scientific HOLD preserved.

## Inputs and limits
Pinned summary and monthly hashes of completed Batch02 and Batch06.
2016 + 3456 underlying simulated strategies, 119 full months
2017-01 through 2026-11. Different vendor snapshots and retrospective
strategy families; fixed survivor-selected universe, no independent
stock certification. Each strategy is treated as a hypothetical,
fractionally subscribable fund sleeve with its existing monthly net
return. This is not a replay of underlying security orders or proof of
investable capacity; sleeves overlap holdings, differ in path-dependent
state, and cannot be assumed to be real redeemable funds. Subscription/
redemption at a common month boundary and scaling of underlying returns
are simplifying assumptions. Underlying costs are already in each
simulated path. Extra sleeve-switching costs are hypothetical; no actual
security transition, bid/ask, taxes, spread, slippage or fund fee verified.

## Fixed dynamic grid
2 rank benchmarks (SPY/QQQ exposure-matched diagnostic paths),
3 underlying cost tiers (20/40/80bp), 3 cohorts (Batch02, Batch06, pooled),
2 rank lookbacks (24/36 months), 2 metrics (mean monthly excess, mean/SD
of monthly excess), top1/5/20 sleeves, equal or inverse monthly return
volatility allocation, full or half-invested if chosen trailing excess
mean <=0, 3 extra switching fee rates (0/20/80bp per gross traded dollar).
2592 dynamic cases. Rank on strictly preceding months; deterministic ID
ties, zero variance excluded for risk-scaled ranking. Initial hypothetical
cash 100000, fractional units, no borrow, cash earns zero. Solve target
holdings after fees by fixed point and independently reconcile each
month. Cash sales/buys at a single hypothetical monthly boundary;
gross traded notional includes initial investment and buys plus sells.
Return paths Jan2020-Nov2026 (83 months). Monthly-end MDD only.
Exposure-matched frictionless benchmark weighted by sleeve holdings at
month start; not independent alpha or a tradable risk-equivalent account.

Static comparators: equal allocation monthly rebalanced across all
same-cohort sleeves at same extra fee, plus equal initial buy-and-hold
(no later extra fee); 108 full-window controls. Static equal can be a
weak or risk-mismatched comparator; outperformance alone is not alpha.

Nested selector: among 48 dynamic policies in each cohort and fee,
rank prior 24 months of already simulated policy net returns minus
same-cohort static equal returns, by mean or mean/SD, select annually.
Replay chosen policy's target weights in a separate self-financing ledger,
never concatenate NAV paths. Jan2022-Nov2026, 59 months, 108 nested cases,
54 same-period static equal controls. 540 dated choice records. The
selection rule itself was motivated by previously observed data, so
not an untouched independent holdout even with time-ordered folds.

Totals: 2862 simulated sleeve paths, 233658 monthly rows. Six allocation
matrix jobs (477 paths each). Paired centered common-month bootstrap
joint max statistic on monthly net return difference versus static
equal, 1/3/6-month blocks, 2000 shared draws. Separate family per rank
benchmark, block and full/nested window; 8100 cells in six jobs.
Report all three block tests within each distinct policy; no assertion
that the two rank benchmarks define identical policies. Does not
correct every prior research decision or certify a tradable strategy.

14 CI jobs (contracts, six allocations, six robustness, aggregate).
No raw price or signal data published. Cross-snapshot comparability,
source certification, survivorship-free history, real security-level
switch replay, and independently captured prospective outcomes remain
HOLD. Initial 48 task denominator unchanged.
