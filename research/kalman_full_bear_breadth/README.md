# Full Bear breadth versus restricted signals (research only)

2026-12-02: actual authorized NGKR-SAL-TH Windows runtime, Python 3.12.10, NumPy 2.3.5, pandas 2.3.3, PyArrow 24.0.0, scikit-learn 1.9.1, exchange_calendars 4.13.3, reused isolated temporary environment. Original source 06c66c0fea6de93eeb581ce856d648d24c0ff942; source run 45382109010 and exact 187 payload members; 59,150 adjusted-close lineage checks, 727 sessions. Previous PR #1281 independently passed, prior artifact 15593792503 from run 46861873234; inner report SHA256 db24e5eebf18eba3d59fc896c562683fdacae5773f9a49693e547c8a0ed05f27. Two remote runs ended exit 0, 276 cash scenarios, 252 matched-ticket-notional diagnostics, 108/108 PR #1281 parity (max error zero). 60 model coverage rows, 89/89 original signal keys, max score error 1.4610535e-13 and label error 9.8879238e-17. 980 eligible rows, 267 raw qualifying candidates (217 PRIMARY16); old 89 (74 PRIMARY16). Old versus full signal dates 35/47 of 49 gate dates (PRIMARY16 31/47), count correlation .565/.582. All labels mature in frozen archive.

PRIMARY16 POS5 actual independent cash ledger, total returns (%) at 20/40/80bp, close MDD (%) at 20bp:
- Old stock lots: 32.814/30.228/25.207; -8.246.
- Full raw stock lots: 10.553/7.800/2.500; -13.527.
- SMH old capped count lots: 25.455/23.019/18.290; -7.470.
- SMH full capped count lots: 10.523/7.599/1.980; -17.585.
- SMH market dates: 13.555/11.346/7.061; -13.234.
- SMH full raw substituted lots: 6.247/3.602/-1.493; -17.332.

Matched ticket-notional, 20bp PRIMARY16 POS5, equal sum of notional weights over four-session horizons. SPY/QQQ/SMH mean net percent:
- Market date 0.415/0.720/1.424
- Old capped count 0.684/1.059/1.979
- Full capped count 0.158/0.425/0.788
These are retrospectively normalized, non-compounding diagnostics, not an executable policy or a cash ledger. Actual portfolios have different exposure. SMH full minus old capped count -1.1906pp, 9,940 valid of 10,000 paired 20-session block draws, percentile range [-2.1680,+0.1952]pp, nonpositive 95.845%; six contiguous eligible gate-run omissions all negative. Across 3 ETFs x 4 contrasts: 120,000 attempted draws. Prior full report digest observed 4d500428fa869826901964c0a670dacd1d976417efb26e3ec611c2a664f745f.

Hypothesis revision: the original per-symbol nonoverlap / reentry restriction is a candidate explanatory factor; cannot identify causal effect, distinguish duration/selection/capacity in the next fixed historical diagnostics. More raw signals did not improve this inspected sample. No new thresholds selected, source/PIT/listing HOLD, #1078 unchanged, no production data/schedule/broker/LIVE changes. Child of #1281; no main merge. PR-only standard reader CI and synthetic contracts required.
