# Cost-aware grid protocol v1 (TRAINING ONLY, HOLD)
Recorded 2026-11-30 after exploratory training replay 46405540326, before any new validation/OOS access in this worker. This is a proposed preregistration for the next training experiment, NOT a final strategy freeze, approval, or proof of historical holdout blindness.

## Frozen scope
- Sampling plan SHA256 8e8954445d4645bdd47342a9d1957a8a8456c86936355602629e5eae85077519; 2024 train, Feb-Dec 2025 validation, Feb-Oct 2026 OOS; January embargo months. No replacement after outcomes, no imputation.
- Reference code bf734151f1b1179f887f86d22cf700746e4842d9. Existing 120-minute warmup and complete 60-minute scored target; only prior completed minute indicators. Use normalized prices with first target midpoint=10000; identical observed bid/ask path per variant.
- Primary hypothesis: cost2 reduces losses versus the unchanged adaptive control; absolute positive net PnL under both cost profiles is separately required for profitability. Secondary diagnostic comparisons: cost2_macd and cost2_adx versus cost2. Cost2_all and other already examined rules remain exploratory only. No per-symbol tuning. No selecting on validation or OOS for this proposed single primary hypothesis.
- Exact existing rule: ATR/(spread+2*(0.25+0.10)) >= 2; MACD line * histogram > 0; ADX >=25. Design fees remain fixed at low profile even under high execution cost. Grid spacing max(0.25, ATR, 4*spread, 8*(0.25+0.10)). Existing simulator configuration unchanged: step 2, levels 11, units 1, take/stop 10/10, maximum basket duration 300s, max gap 120s, max spread/step 0.25, maximum positions 11, illustrative capital 120000. Do not interpret normalized PnL as account returns.
- Fixed-grid baseline, adaptive control, and no-trade reference must be shown separately; no-trade never counts as a successful active strategy.
- Execution cost profiles per unit per side: fee/slip 0.25/0.10 and 0.50/0.25, observed spread, exit delays 0/50/100/250/500/1000ms, separate entry/cancel stress where supported. Combined latency, partial fills, funding, financing, margin, actual liquidity remain unmodeled and HOLD for full risk certification.

## Proposed conservative minimum before any strategy freeze
All thresholds below are research screening defaults chosen prospectively for the next training tranche, not statistically justified power or user-approved risk limits. Insufficient coverage is HOLD, not a failure or success.
- At least 16 distinct eligible training dates, 100 ready scored asset-hour blocks, and at least 12 ready blocks per each of five assets. Each candidate evaluated for promotion must have >=30 closed filled baskets across >=10 distinct dates. Zero fills remain zero exposure, not evidence of profit.
- Report paired same-block and date-cluster outcomes; high and low cost net PnL positive, high cost paired improvement over control positive. Report all per-asset results and missingness; no asset-level promotion from pooled results.
- Report cost decomposition, fill/basket counts, gross/net, paired delta, drawdown on simulated paths, latency censored count. Any unreconciled accounting or leakage is HOLD.
- Exploratory paired date-cluster bootstrap >=20000 draws, seed 20261130; report 95% interval, CVaR5%, drawdown distribution, fraction negative. For later risk approval require more independent dates and a contiguous time-series/block dependence design, real exposure assumptions and explicit approved risk budget. Do not estimate ruin from these sparse blocks.
- Training selection and risk criteria must be finalized and committed with exact code/config/data hashes before opening validation. A separate final model freeze is required before OOS. This document does not grant access. No holdout acquisition or execution is added by this commit. Existing backfill runner remains train-only.
- If screening fails, record negative evidence; do not loosen gates to promote a candidate. Revised hypotheses require a new version and untouched evaluation data.

## Current evidence
118/360 train, 26 warmup hours, 11 ready blocks on six dates, high-cost losses across all ten tested rules. Cost2_adx low-cost profit rests on one filled leg; not independent evidence. Prior Monte Carlo is exploratory. No data, backtest, OOS, risk or research-ready certification. No broker orders, production deployment or main merge.
