# Bear timing versus selection — exploratory, 2026-12-02

Original frozen run 45382109010, data artifact 14914022566, results artifact 14915505210. Independent local analysis verified 187 member hashes, 26 price assets, 59,150 close lineage rows (maximum absolute error 4.99995e-9), and four archived Bear portfolios (200 scenario fill instances; max equity error 2.91e-11). Local restricted numeric Snappy/Thrift reader, not independent standard PyArrow verification. The proposed PR-only runner uses the original pinned portfolio simulator and standard PyArrow instead.

120 scenarios: 2 original cohorts, cap 3/5, 20/40/80bp, stock lots plus three ETFs for each of three modes. Signal-lot mode retains source signal keys, priorities, holding dates and cash constraints. Date mode buys one fixed-fraction lot on qualifying signal dates; market-only mode buys one lot per original lagged Bear gate date. All 36 stock/ETF paired local comparisons matched exact fill keys. Market-only gate uses original provider-row VIX lag; it is not certified PIT. No prospective data, source certification, strategy promotion or execution.

PRIMARY16 POS5 results (20/40/80bp, percent):
- Stocks 32.814/30.228/25.207
- SMH substituted lots 29.820/27.293/22.389
- QQQ substituted lots 14.204/11.984/7.674
- SPY substituted lots 10.842/8.689/4.507
- SMH one per signal date 11.645/10.257/7.536
- SMH one per market date 13.555/11.346/7.061

49 common fills at 20bp, stock/SMH mean close exposure 4.056/4.047%. Stock minus SMH +2.994 percentage points; 10,000 paired 20-session circular block draws gave historical difference percentiles [-16.993, 1.953, 33.020] pp, nonpositive 41.87%. Six contiguous *eligible gate* runs (not independent broad bear episodes); omitting one at a time and rerunning independent cash ledgers gives -1.855 to +7.739 pp at 20bp. Same examined history, conditional resampling only. Do not promote.

Independent standard-reader run must pass before adopting this research module. No change to #1078, original inputs, models, journals, schedules, Drive, broker or LIVE. Branch/PR based on #1075, not main.
