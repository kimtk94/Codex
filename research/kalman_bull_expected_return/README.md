# Frozen Bull expected-return and fixed Bear combinations — research only

Actual authorized NGKR-SAL-TH isolated Windows replay, exit 0 (97.93s), frozen original source 06c66c0fea6de93eeb581ce856d648d24c0ff942, exact 187 payload members, 59,150 close lineage observations, 727 sessions through 2026-11-23. Aggregate report SHA256 d1703b3c7b991b85cb37ab22923b53670f733c9a181bf7875fe8eae012b51c3d, local script SHA256 8594692c098b5694093b564dacccb6b949c931c9bf577e125452cefcee2cdb07d (Windows newline convention). Original 60 annual folds, 14,460 completed test rows, 1,200 raw logistic qualifying rows, 439 logistic and 1,061 trend candidate keys exact (score error 9.39249e-13, label error 9.97466e-17). 24/24 original stock ledgers matched exactly, 120/120 stock/SMH paired fill key sets matched. Previous #1288 4/4 CI passed (run 46866795722); Bear signals unchanged. This child PR has its own five synthetic contracts and independent PR-only replay, not yet verified.

Models: pooled separately for each cohort and each year 2024–26; 21 original features; training only mature prior-year bull observations. Ridge alpha10 LSQR; unbalanced logistic C=.2 for win probability and separate nonnegative predicted gain/loss magnitudes from two fixed Ridge fits; EV = P(win)*gain - (1-P(win))*loss. Symbol historical mean comparator. Not a claim of calibrated probabilities. PRIMARY16 training rows 17,938 / 21,810 / 25,106; test rows 3,872 / 3,296 / 3,328. Models and eligibility fixed at nominal 20bp label convention; 40/80bp stress changes symmetric execution friction only. Candidate nonoverlap fixed at original rule; rank-only arms preserve original candidates, filters applied after original nonoverlap, all-positive arms apply expected-positive gate before nonoverlap. 10 Bull modes x 2 cohorts x 2 caps x 3 costs x 2 assets = 240, plus 3 fixed-Bear combinations x 2 cohorts x 2 caps x 3 costs = 36. Total 276 cash scenarios. 11 paired historical 20-session block contrasts x 10,000 draws.

PRIMARY16 POS5 stock total return percent at 20/40/80bp, MDD percent at 20bp:
- LOGISTIC 5.537/-6.046/-25.520; -17.214
- TREND -23.525/-39.709/-62.521; -34.449
- FILTER_RIDGE 16.114/5.398/-13.142; -16.697
- ALL_RIDGE 21.055/-7.512/-46.011; -29.625
- ALL_PRIOR 43.650/9.879/-35.712; -30.044
- ALL_EV 90.463/46.433/-13.437; -25.254
- LOGISTIC_PLUS_BEAR 45.928/27.785/-1.989; -17.214
- ALL_EV_PLUS_BEAR 144.650/85.327/6.358; -25.254

ALL_EV stock vs SMH matched-date-lot cash ledgers 90.463% vs 3.102% at 20bp; not identical dollar exposure. ALL_EV_PLUS_BEAR annual 2024/25/26 partial returns 26.696/71.090/12.865%, at 80bp -2.138/26.846/-14.321%. Mean close exposure 57.257% vs original combined 27.374%; 696 vs332 fills; Sharpe (cash zero) 1.351 vs .824. Thus not exposure-matched alpha. Paired combined historical bootstrap delta +98.722pp, percentile range [-30.393,+351.422]pp, nonpositive 7.35%; no independent confirmation. ALL_EV annual prediction correlations on PRIMARY16 .0868/-.0307/.0319; pooled .0277, RMSE .04845 vs symbol prior .04822. Rank-only replacement on original candidates did not show clear improvement (stock 20bp 5.049% ridge, 5.751% prior, 1.664% EV vs5.537% original). Large portfolio return contrasts cannot be interpreted as strong general predictive accuracy. Next compare equal exposure/turnover controls, alternative benchmarks, sector concentration, execution cost and risk budgets; then independent prospective study, not retuning this history.

Previously inspected fixed universe, adjusted price/source/PIT/listing HOLD; historical bootstrap descriptive. No new holdout, #1078 changes, model promotion, live trading, main merge, schedule or production writes. Research child of #1288 only.
