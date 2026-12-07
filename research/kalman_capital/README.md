# KALMAN Batch02: cash-constrained portfolio and paired stress candidate

Stacked on Batch01 PR #1373, pinned parent 3eb90ae3fcdc789bd6d62fe4bfe2ebd5b8be692d.
Research-only candidate, not central registry activation, no scheduled execution,
production, live trades, broker/gateway, credentials, Drive or Neon writes.
Scientific HOLD remains. No raw prices or individual trade/prediction uploads.
All returns are retrospective vendor-adjusted simulations.

## Frozen pilot grid
2010-01-01 through 2026-12-04 input; 2017-2026 evaluation (partial final year).
32 existing direction/horizon combinations, 7 allocation policies, 3/5/10
maximum simultaneous positions, 20/40/80bp round trip: **2016 portfolios**.
All cases use the same newly collected hashed snapshot; compare 26 symbol
file hashes to Batch01 CI, and disclose any mismatch without attributing
byte differences to specific price revisions. IONQ excluded throughout due to
unresolved SPAC identity; 19 ex-post selected names, not dynamic universe.
No changes to existing source finality, forward journal or CA HOLD gates.

Single 100,000-unit synthetic cash account, fractional shares, long-only,
no financing or leverage; signal after previous close, next open fill,
h-th subsequent close exit, two half-fees, no close sales funding earlier
open buys. 3/5/10 slot cap, individual target cap min(40%,1.5/slots),
cash shortfalls proportionally reduce orders. Signal at previous exit
date is conservatively not re-entered. Terminal cutoff known in advance.

Allocation policies: equal; relative signal rank (equal score ties same
weight); inverse trailing 20-day volatility; 1/4 mean/variance approximation
to Kelly from at least 30 matured selected outcomes in trailing 252 sessions,
0 to 15% of equity; candidate-basket risk parity using shrunk trailing
60-session covariance; long-only simplex mean-variance candidate basket
using 0.25x historical mean and fixed risk penalty 5; downside budget
1% equity divided by max(1%, 2*vol20*sqrt(h)). Kelly estimation cost 20bp.
The latter is a downside proxy, not a stop-loss or guaranteed loss cap.
Covariance weights are candidate-basket approximations, subsequently subject
to selection, caps and existing holdings; not exact whole-account optimizers.
No threshold search or strategy promotion.

Cash/equity paths, close-only MDD, zero risk-free Sharpe, exposure, costs,
roundtrips, turnover, annual and monthly compounding. SPY/QQQ buy-and-hold
and frictionless exposure-matched overnight/intraday benchmark. Matched
benchmark is diagnostic, not fully friction-matched or an independent alpha
test. Uses retrospective adjusted bars, not verified broker fills.

Parallel workflow: contracts; one public-data snapshot plus four internal
portfolio processes; four horizon matrix stress jobs; independent aggregator.
2016 portfolios x 3 paired circular monthly block lengths (1/3/6) = 6048
stress cells, 1000 draws each. Same month draws per horizon/benchmark.
119 full months through Nov 2026; partial December excluded from bootstrap.
Monthly-end simulated MDD is not daily-close MDD; neither captures intraday
risk. 20,160 annual and 241,920 monthly aggregate rows; no raw market bars.
All grid cases are reported, not ex-post champions. Future evidence, dynamic
historical universe and multiple-testing corrections remain pending.
