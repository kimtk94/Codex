# Batch04: matched-intent execution and source audit candidate

Stacked on completed Batch03 PR #1376 at b3884834680264eb0bbe35ef25b91ffd2efdd5d5.
Research-only candidate; no central scope activation, main writes, live orders,
credentials, broker/gateway, schedule, Drive/Neon or production changes.
Scientific HOLD preserved. Raw market bars, paths, trades and predictions
are not uploaded. No claim of broker fills or actual market impact.

## Frozen experiment grid
2010-2026 input; 2017-2026 evaluation (2026 partial). Nineteen selected
surviving names; IONQ excluded pending identity resolution. One hashed
vendor-adjusted daily snapshot per run. Six signal models (benchmark,
trend, momentum, mean reversion, causal Kalman, seven-year logistic),
three planned horizon windows (4/10/20 sessions after signal), three entry
schemes (next open, next close, two preplanned half-notional next opens),
seven exit policies (time; fixed stop/target, 1.5 and 2 volatility-scaled
barrier pairs, with stop-first and target-first separately), three roundtrip
base cost assumptions (20/40/80 bp), three hypothetical intended dollar
notionals (5k/25k/100k). 3402 cases, 34020 annual rows, 1458 ambiguity
comparisons. 18 matched signal/horizon groups, four internal workers.
Notional tiers are test inputs, not position recommendations.

All signal features available at signal close; logistic training labels
must mature before test year. No future-label filtering for test signals.
Same planned spacing and fixed terminal cutoff across all policies;
no early-exit recycling or favorable trade replacement. All entry variants
share the same fixed deadline, not the same holding duration; later entry
shortens exposure. Each staggered tranche is preplanned independently,
including if the first tranche already exited. Evaluate identical intents
and fail if any selected full daily path is unresolved. Time exit at last
close. Barrier model with gap-through stop at opening price and favorable
target gaps capped at target; close-entry excludes earlier intraday range.
Same-bar ambiguity is bracketed by assumed stop-first vs target-first;
these are scenario envelopes, not guarantees or recovered intraday order.

Fixed barriers 3%/6%; volatility barriers use 1.5 or 2 times trailing
daily volatility times sqrt(planned horizon), clipped to 0.5%-25% stop
distance, target twice stop distance. Fixed input parameters, no tuning.
Capacity capped at 1% of trailing 20-session median vendor dollar volume
as of signal, scaled into intended notional. Signal-time proxy only,
not order-book depth. Modeled half-base fee plus capped square-root
impact proxy per side, based on lag-available ADV and volatility. Proxy
not calibrated to actual fills; no inferred bid-ask spread. Unfilled
notional earns zero. Not a cash-constrained multi-position portfolio.
Metrics include paired delta vs next-open/time for same intents/cost/size,
mean net intended and invested, lower-tail ES, ambiguity widths, annual
reconciliation. No strategy promotion from retrospective comparisons.

## Source audits
Compare current symbol file hashes to Batch03 aggregate source manifest
(run 47842106649). Hash differences cannot establish price restatement.
Count daily vendor adjustment-factor changes as flags only; issuer
certification remains zero; no fabricated corporate action ledger.
Compare VIX to Cboe close if accessible; no independent stock certification.
Three symbol probes (SPY/QQQ/NVDA) x three bounded intervals (1m/5d,
5m/1mo, 60m/1y) report only actual response metadata. Never use recent
bars to certify ten-year intraday coverage, quote depth, NBBO, forward
validation, or execution. Access failure remains HOLD; no bypass/retry
around provider restrictions. Intraday audit is independent of daily study.

Six CI jobs: contracts, daily execution, three symbol matrix access probes,
and independent aggregate. All scientific approval remains HOLD.
