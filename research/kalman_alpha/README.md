# KALMAN Batch07: relative-return forecasts and temporal stability

Research-only continuation on Batch06 draft PR #1383, pinned parent
d9c94401afa98ca782d2d62690e19591b48ec441. No dependency on completion of
Batch06 numerical outputs. Does not modify existing workflows, main,
central scope, scheduler, broker, live orders, credentials or production
writers. Scientific acceptance stays HOLD. No raw market bars or
individual predictions uploaded.

## Alpha grid
2010-2026 input, 2017-2026 walk-forward evaluation (partial final year).
One shared retrospective vendor daily snapshot, fixed 19 selected names
excluding IONQ. Survival and source bias unresolved. Three prediction
targets: stock next-open to h-th close return minus same-interval SPY;
minus QQQ; minus prior-session 60-day daily beta times SPY. Beta clipped
to [-2,4], calculated before signal, not a traded hedge or proof of
risk-adjusted alpha. Four horizons (1,4,10,20), Ridge and fixed histogram
gradient regression, 3/7-year windows including disjoint prior-year
calibration, price-only nine vs full 27 feature families. 96 models, 960
annual folds. Scale fit on training; training target clipped to [-.5,.5];
calibration intercept estimated from matured previous-year residuals.
Baseline is previous calibration-year mean target; actual test MSE,
rank IC and sign accuracy reported without clipping. Inference needs
known features, not known future outcomes. No OOS tuning.

3 top-slot counts (1,3,5) x 3 cost tiers (20,40,80bp) = 864 selection
cells and 8640 annual summaries. Fixed nonoverlapping anchor schedule
every h+1 market sessions, fixed end cutoff, forecast > cost; tie breaks
by symbol only. Fail selected unresolved outcomes, never replace with
better later outcomes. Per-anchor arithmetic return over intended slots,
unused slots zero; actual stock net and hypothetical relative net reported
separately. Not a cash ledger, compounded return, tradable hedge or actual
fill. No strategy promotion.

## Prior stability
Use completed Batch02 immutable aggregate artifact, pin exact summary
and monthly hashes. 2016 simulated paths x two exposure-matched
frictionless benchmarks x 14 retrospective windows (full, three fixed
calendar eras, ten leave-one-year-out) = 56448 cells. 119 full months
Jan 2017-Nov 2026. Leave-year-out statistics use remaining arithmetic
monthly excess, not stitched equity paths; no calendar-era market-regime
causal claim. Six jobs by benchmark and cost. In each, 672 portfolios,
14 windows, 9408 cells. Rolling rank persistence: 24/36 preceding months,
mean excess or risk-scaled excess, next calendar year's mean excess
(2026 Jan-Nov); 28 diagnostics/job, 168 total. Stable ID tie break;
zero-variance risk-scaled scores unevaluable. Compare top/bottom decile
future medians and rank Spearman; no path splicing or investable selection.
All historical data have been repeatedly examined; these are exploratory
diagnostics, not independent held-out results or multiple-testing p-values.

Nine CI jobs: contracts, four-process common alpha study, six independent
stability matrix jobs, aggregate. Verify exact counts, annual sample
reconciliation, cost monotonicity, lagged folds and prior Batch03 receipt.
Initial 48-task implementation denominator unchanged; follow-up extensions
are separate. Data certification, dynamic delisted universe, prospective
evidence and across-batch multiplicity remain HOLD.
