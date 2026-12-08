# KALMAN Batch06: integrated retrospective portfolio candidate

Stacked on verified Batch05 PR #1382 at 26647d060bb2b3cd247982cfa17fd61c2d79e562.
Research-only draft. No central activation, main changes, automatic Worker,
live signals, broker orders, scheduling, credentials or production writers.
Scientific acceptance remains HOLD. No raw vendor bars or individual
predictions/trades uploaded. All simulated dollars are hypothetical.

## Fixed study grid
2010-2026 data; 2017-2026 OOS (partial final year). 19 fixed surviving
candidates excluding IONQ; one hashed vendor-adjusted daily input snapshot.
Retrospective source, not dynamic historical universe or certified closes.
32 forecast configurations: 4 horizons (1/4/10/20), 2 models
(Logistic/Ridge), 2 trailing windows (3/7 years including calibration year),
2 feature families (9 price variables vs full 27 variables). Batch05 results
motivate this retrospective comparison, but are not independent evidence.
Common support across families. Inference rows require only current
features, including ADV and risk variables, never known future outcomes.
Annual training and prior-year calibration separated by matured label dates.
No training scaler fit on test data. Forecast P(net at 20bp > 0) and
gross expectancy via prior calibration conditional means; no claim of
accurate cost-specific win probability.

Each configuration is replayed for 108 fixed policies:
3 gates (p>=.55; p>=.50 and estimated net edge>0; p>=.50 and net edge>.003),
3 sizing methods (equal, inverse volatility, positive net edge/volatility),
2 concurrent position limits (3/5), 2 new-buy exposure targets
(fixed 80%; 80% normally and 35% during prior SPY bear/VIX>=25),
3 base roundtrip cost assumptions (20/40/80bp). 3456 portfolios;
34560 annual rows, 414720 monthly rows, 320 model-fold rows.
All cases reported including losses and zero-trade cases. No winner promotion.

Cash-constrained long-only hypothetical $100k starting balance; fractional
shares, next open entry, h-th subsequent close exit. No same-day close sale
funds available at earlier open, no borrowing, fixed terminal cutoff,
conservative reentry spacing. Rank by probability or estimated edge
at signal, depending on gate. Estimated capacity 1% trailing median
20-session vendor dollar volume. Half base fee plus capped square-root
impact proxy (.5 coefficient; .025 cap) calculated from entry notional
and signal-time volume/volatility; same per-side rate applied to exit
proceeds. Neither market depth nor actual fills verified. Risk target
limits new purchases, not forced liquidation or guaranteed drawdown.
No portfolio leverage, negative cash or unsettled terminal positions.
SPY/QQQ exposure-matched frictionless benchmarks split overnight/intraday
exposures; diagnostic comparisons, not independent investable portfolios.

## Joint robustness
Six independent matrix jobs, 2 benchmarks x 3 circular block lengths
(1/3/6 months). 119 full months through Nov 2026, 2,000 shared draws per
family. 20,736 max-statistic cells; 12,000 joint block resamples and
41,472,000 scenario-draw pairs, not independent tests. Exclude zero-variance
paths from p-value calculations, report intersection of all six tests.
Approximate retrospective multiplicity diagnostics; not new held-out
evidence, not formal DSR, no selection by minimum p-value. Multiple testing
across all historical research batches remains unresolved.

Nine CI jobs: contracts, shared snapshot and four parallel horizon workers,
six robustness matrix jobs, independent aggregate. Verify exact grid,
annual/monthly compounding, cash/position limits, input hashes, immutable
Batch05 receipt. Source and prospective evidence remain HOLD. This
prototype is not a production execution or investment decision engine.
