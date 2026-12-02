# Frozen Bear reentry and repeated-signal diagnostics

2026-12-02: actual authorized NGKR-SAL-TH Windows standard PyArrow runtime, isolated existing venv. Source 06c66c0fea6de93eeb581ce856d648d24c0ff942; exact 187 payload-member digests and 59,150 close-lineage checks, 727 sessions. Previous #1285 independent run 46865250023 passed; aggregate artifact 15593499705, inner report SHA256 c868ea62df329a25492368e292ab5d58601486c429ac2964645dc985bc5098ce. Actual local reentry.py run exit 0; 60/60 original model coverage rows, 89/89 archived nonoverlap keys, max score difference 1.4610535e-13, label difference 9.8879238e-17. 267 full candidates (217 primary16), 980 eligible symbol-dates on 49 gate dates. 384 cash scenarios, 60/60 #1285 prior scenarios reproduced exactly (maximum error zero), 288/288 stock/ETF paired fill-key comparisons equal. Four fixed paired block contrasts x 10,000 draws, overlapping labels preserved. Local output SHA256 b3dce7dbf5d0c72074ad3f76901359c9db1b809d789f9324c9f5ee92879982a8. Repository version uses sibling breadth module rather than local isolated path fallback; independent PR CI pending.

Gap denotes minimum session distance between the previous retained **candidate's scheduled exit** and new signal date. GAP0 allows signal on previous exit close; GAP1 exactly reproduces original nonoverlap; 2/3/5/10 fixed comparisons. RAW has no candidate prefilter but original cash ledger still refuses duplicate held source symbols. STREAK_FIRST permits first qualifying session per consecutive streak per symbol. No new threshold training, no execution-driven cooldown or position exit change.

PRIMARY16 POS5 at 20/40/80bp, stock total return % and 20bp MDD:
- RAW 10.553/7.800/2.500; -13.527; 217 candidates/63 fills.
- GAP0 9.170/6.624/1.711; -13.336; 88/59.
- GAP1 32.814/30.228/25.207; -8.246; 74/49.
- GAP2 21.484/19.219/14.815; -6.819; 67/47.
- GAP3 9.410/7.449/3.633; -12.683; 64/45.
- GAP5 3.841/2.061/-1.408; -15.782; 58/43.
- GAP10 -4.919/-6.098/-8.411; -14.102; 44/31.
- STREAK_FIRST 17.470/15.140/10.620; -9.011; 79/50.
SMH replacement GAP1 29.820/27.293/22.389; GAP2 23.528/21.225/16.749. Different exposure across policies, sparse historical sample; GAP1 performance concentrated in 2025. No selection based on inspected outcomes.

At candidate level (gross minus 20bp, overlapping horizons), PRIMARY16 retained74/blocked143 mean net +2.2805%/+0.8218%, win60.81%/54.55%, severe >=5% loss8/74 and33/143. Pooled delta +1.4587pp, same-date equal-weight delta +0.0932pp on25 matched dates; 9932 valid of10k historical paired block draws percentile range [-1.6636,+3.9913]pp. Streak-first79/repeat138 mean1.3233/1.3169%, severe9/79 vs32/138; same-date delta -0.9408pp (24 dates). Pooled association substantially confounded by date and market exposure. Do not interpret as causal effect of cooldown. Next: actual fill-driven spacing, rejected candidate state, date-matched alternative and score change; preserve fixed historical inputs, existing primary protocol #1078 and HOLD. No source certification, new holdout, strategy promotion, main merge, broker, production or schedule writes.
