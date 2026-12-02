# Frozen strategy attribution — research only

Actual authorized NGKR-SAL-TH isolated Windows standard-reader replay, exit 0 (53.75s), frozen original source 06c66c0fea6de93eeb581ce856d648d24c0ff942 and original 187-member digests, 59,150 adjusted-close lineage checks, 727 sessions through 2026-11-23. Prior #1292 CI 4/4 passed, independent run 46869525877, artifact 15598410798, inner report SHA256 26d798415ab082227e14187bfaefc0800d21c80a0767954abf1515f989651c2d; all 120 prior local and independent fill counts and return/MDD/exposure values equal (max error 0). New local report SHA256 0d280edc7997335c7f26f81e30cfebbe5e70d425afa6ce65ac8df0b7acab875d; local script SHA256 6c7d170cee19a20b31758e7706d9c5781e87c208ad6bc390d151208b7389ab34 (Windows line endings and isolated import fallback). Repository uses pinned sibling module and independent prior artifact hash.

Four fixed #1292 arms, 2 cohorts x 2 caps x 3 costs x 8 cash arms = 384. Each configuration has stock ledger, independent SPY/QQQ/SMH substitution ledgers and four fixed omission replays (NVDA/AMD/AVGO/MU together, or signal years 2024/2025/2026 separately). No retraining or threshold changes. 48/48 prior metric parity, max error zero; 144/144 ETF fill-key matches; 144 identical-ticket-notional comparisons, 48 realized PnL breakdowns, 40,000 paired historical block draws. ETF substitution retains source symbol lot identity, next-open/fourth-close, no leverage; dollars and risk differ. Exact source entry dollar comparison is descriptive, not independently funded. Fixed omissions alter the competition for slots, are not causal, and are not new holdout.

PRIMARY16 POS5 20bp total returns %, stock / SPY / QQQ / SMH / NO_SEMI4 / NO_2025:
- ORIGINAL 45.928 / 5.857 / 7.272 / 37.939 / 8.258 / 11.878
- EV 144.650 / -3.717 / -7.889 / 21.079 / 63.244 / 44.543
- HALF_BULL 79.537 / .742 / .616 / 21.171 / 35.865 / 24.193
- COST_VOL_BULL 70.869 / -3.043 / -5.888 / 15.673 / 33.271 / 20.396

HALF_BULL stock-SMH historical paired 20-session block delta +58.366pp, percentile range [+9.150,+118.514]pp, nonpositive 0.97% of 10,000 draws. EV delta +123.571pp, range [+20.488,+306.826]pp. Both are inspected historical comparisons, not prospective evidence, and do not address all comparisons jointly.

HALF_BULL matched 696 tickets, identical source entry notional $10,434,645.88, realized stock net $79,536.82, ETF counterfactual SMH $25,450.28, SPY -$2,238.37, QQQ -$3,306.39. Per dollar weighted net .762238%, .243902%, -.021451%, -.031687%. Source four semi symbols net $57,549.32 (72.36% of total net), 2025 signal cohort net $51,590.38 (64.86%), PLTR $31,403.55. These overlap. Total positive trade PnL $260,186.35, gross loss $180,649.54, four largest positive-PnL symbols account for 62.53% of gross positive PnL. Not a recommendation to exclude or prefer a named symbol.

Across 12 cost/cap/cohort configurations per policy, original stock beats all three ETFs in 6/12, each of EV/HALF_BULL/COST_VOL_BULL in 12/12. Positive NO_SEMI4 counts 3/7/8/11; positive NO_2025 counts 2/9/11/12 respectively. These are correlated stress settings, not independent observations. PRIMARY16 POS5 80bp HALF_BULL base +15.357%, NO_SEMI4 -9.985%, NO_2025 -5.329%; COST_VOL_BULL +24.083%, NO_SEMI4 -4.326%, NO_2025 +5.268%. Joint omissions not tested. Higher cost settings of COST_VOL_BULL have different candidate sets. No claim of risk-matched alpha or independence.

See VALIDATION_PLAN.md for a proposed, not activated, frozen prospective comparison. Historical source/PIT/listing HOLD remains. No #1078 edits, new data access, model promotion, live trading, operational data/schedule/Drive/broker writes, or main merge. PR-only standard-reader replay and four synthetic contracts pending.
