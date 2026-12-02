# Bear market entry intensity — frozen exploratory comparison

Child of PR #1280, which passed four workflows and its independent real-data replay. The local 2026-12-02 result uses the same 187 SHA-pinned payload members, 26 market assets, 59,150 verified adjusted-close lineage observations and 727 sessions. Restricted numeric reader plus independent ledger; direct comparison with the standard PyArrow PR #1280 report (artifact 15594281093, inner SHA256 3780d664287f560251a36754411b7af0f5176823b77910bcdcffa6275b8eb4f9) reproduces 108/108 ETF scenarios (maximum return/MDD difference 2.22e-16; identical fill counts). 360 scenarios: 10 fixed modes x 3 ETFs x 2 cohorts x 2 caps x 3 costs. No parameter search.

PRIMARY16 POS5 SMH at 20/40/80bp (% total returns, 20bp close MDD):
- Original signal lots 29.820 / 27.293 / 22.389, -8.720.
- Capped count-weighted date lots 25.455 / 23.019 / 18.290, -7.470.
- Market-only date 13.555 / 11.346 / 7.061, -13.234.
- Signal date one lot 11.645 / 10.257 / 7.536, -8.435.
- Breadth >=2 9.727 / 8.802 / 6.976, -5.813.
- VIX5 falling 8.625 / 7.749 / 6.019, -5.709.

49 eligible gate dates, PRIMARY16 count distribution zero 18, one 10, two 11, three or more 10. Exact four-session SMH date-level mean net 20bp returns 0.642%, 0.978%, 2.942%, 1.607% respectively: not monotonic; overlapping windows, small sample. Count-weighted vs one-lot date strategy historical paired 20-session block 10,000 draws difference percentile range [-5.118,11.780,53.262] pp. Exposure differs (4.033% vs 2.570% prior close mean), so higher return is not proof of timing edge. No independent statistical confirmation, no strategy selection. 40,000 descriptive joint draws across four fixed contrasts.

The counts are archived nonoverlap candidate counts, not full model breadth. New VIX and sector features are lagged on SPY session grid, missing values abstain. All execution is retrospective cash simulation, adjusted source and PIT remain HOLD. No #1078 change, operational data write, schedule, broker or live changes. Reuse the previous PR-only workflow with a separate head condition; no main merge or new scheduled writer. Independent standard PyArrow result remains pending until CI and artifact checks complete.
