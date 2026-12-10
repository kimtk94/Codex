# KALMAN v4 data: build and integrity audit (2026-12-09 KST)

Run: GitHub Actions `Kalman v4 Data Build and Integrity`, run 48096377073 (push, commit 89d8e51).
Raw vendor data is not committed. The full JSON report is in the job log between
`BEGIN_V4DATA_REPORT` and `END_V4DATA_REPORT`, with SHA-256 of every raw response.

## Credentials

- `FRED_API_KEY` is **not** a repository-level secret.
- It is an Environment secret of `TaehoonServer`, as documented in
  `research/kalman_market_refresh/FRED_SECRET_VERIFY_RUNBOOK.md`.
- The build job runs in that environment. The secret check reported it as present.
- Only that key is passed to the steps, and it is never printed.
- The FRED public CSV endpoint (fredgraph.csv) times out from GitHub runners, so only the official API works.

## Method

**What was fetched**
- Every ALFRED vintage of each series, requested in 3-year real-time windows because FRED caps vintage dates per request.
- Each observation gets its first-release value, its latest value, and the date it first became public.

**Series older than ALFRED tracking**
- Observations dated before ALFRED started tracking the series have no true first release.
- These are flagged `assumed_lag`. Their public date is set to the observation date plus a fixed lag: 1 day for daily, 5 for weekly, 7 for monthly.

**Guard against early vintages**
- A value is never treated as public before the observation date plus that lag.
- This holds even if a vintage claims an earlier date. That happened for VIXCLS (33 observations) and USEPUINDXD (183 observations).

**Checks per series**
- Duplicates, gaps, staleness, FRED "." missing markers, and jumps with robust z > 8.
- Revision size: first release vs latest.

**Cross-checks**
- Against Yahoo: ^TNX, ^IRX and ^VIX.
- Against policyuncertainty.com: the daily EPU file.
- Internal identity: T10Y3M = DGS10 − DGS3MO.

**RSI(14) and MACD(12/26/9)**
- Parameters are fixed in advance.
- Unit-tested against an independent textbook loop, and checked to be causal by truncation.

## Verdict by series

| Grade | Series | First obs | True vintages from | Revisions (first vs latest) | Notes |
|---|---|---|---|---|---|
| A use | DGS3MO, DGS2, DGS10 | 2000 | 2005-06 | ≤0.06% of obs, max 0.28pp | DGS10 vs ^TNX corr 0.99994, median diff 0.009pp |
| A use | DFII10 (real 10y), T10YIE (breakeven) | 2003 | 2005-10 / 2014-01 | ~0 | |
| A use | T10Y3M | 2000 | 2014-01 | ~0 | equals DGS10−DGS3MO exactly on all 6,734 days |
| A use | DFF (fed funds) | 2000 | 2005-06 | 0.2%, max 0.09pp | |
| A use | BAA10Y, AAA10Y (credit spread) | 2000 | 2014-01 | 0.4%, max 0.23pp | replaces the ICE OAS below |
| A use | VIXCLS | 2000 | 2010-11 | 0.2%, max 0.75 | vs ^VIX corr 0.99999; one 2.61pt mismatch on 2026-02-06 |
| B use first release | NFCI | 2000 | 2011-05 | almost every obs revised, mean 0.15, max 0.54 | public about 5 days after the week ends |
| B use first release | ICSA (jobless claims) | 2000 | 2009-05 | 99% revised, max 702k (2020) | public about 5 days later |
| B use first release | UNRATE | 2000 | 2000-02 | 58% revised, max 0.2pp | public about 34 days later; Oct-2025 missing (no release during the shutdown) |
| B caution | DTWEXBGS (dollar) | 2006 | 2019-01 | 89% revised, mean 0.30, max 2.2 | before 2019 only latest-revised values exist, so a small look-ahead remains |
| C caution | USEPUINDXD (daily EPU) | 2000 | 2014-03 | nearly all revised, mean 50 pts, max 1,186 | daily values are noisy and revised heavily; before 2014-03 only latest values exist; use a 30-day mean of the first release and evaluate from 2014-03 |
| C caution | Categorical EPU (monthly, includes trade policy) | 1985 | none | unknown | latest-revised only; trade-policy has 24 jumps with z>8; assume a 1-month lag |
| D exclude | BAMLH0A0HYM2, BAMLC0A0CM (ICE OAS) | 2023-12 | 2023-12 | 0 | FRED provides only 3 years; unusable for a 2010+ backtest |
| D defer | GDELT | – | – | – | DOC API answers 429 and covers 2017+ only; raw event files are GB-scale |

## Other findings

- **EPU source mismatch.** The policyuncertainty.com daily file and FRED USEPUINDXD agree on median, but differ by up to 961 points on single days (2024-06-17, 2024-06-23, 2021-12-23). This is consistent with heavy revision.
- **DGS3MO vs ^IRX.** The median gap is 0.038pp. 17% of days differ by more than 0.15pp. This is expected, because one is a constant-maturity bond-equivalent yield and the other a discount rate. It is not a data error.
- **Large jumps.** The z>8 jumps fall on real events: 2008-09, 2020-03, 2023-03 (SVB) and 2025-04 (tariffs). They were kept, not cleaned.
- **Look-ahead guard.** NFCI has 0 observations public before their own date.
