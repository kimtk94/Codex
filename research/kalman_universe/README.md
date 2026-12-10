# Free point-in-time S&P 500 universe (research only)

Owner rule: free data only. `universe.py` rebuilds historical S&P 500
membership from the MIT-licensed fja05680/sp500 change file, cross-checks
the latest list against Wikipedia, and measures how much of each year's
member universe still has free Yahoo prices. The uncovered share is the
survivorship gap that any single-stock backtest on free data must disclose.
No raw prices are committed. No broker, Neon, Vercel, Drive or LIVE access.

## First audit (CI run 48080395262, 2026-12-08)

- Membership file: 1996-01-02 .. last change 2026-08-18, 495-507 names
  since 2005, 976 tickers ever members since 2005 (473 no longer members).
- Wikipedia cross-check: both have 503 names but 9 swaps after 2026-08-18
  are missing from the free file (e.g. ILMN, OKTA, TWLO in; AES, TTD, WBD out).
  These must be patched before using 2026-09+ membership.
- Free Yahoo price coverage of point-in-time member-months:
  2005 53%, 2010 65%, 2015 73%, 2018 81%, 2020 87%, 2022 91%, 2024 95%;
  overall 76%. 291 of 473 former members have no free price at all.
- 81 tickers have price history starting after their first membership date
  and 51 tickers left and re-entered: likely reused or renamed symbols whose
  Yahoo history belongs to a different company. Exclude or verify them.

Conclusion: free single-stock backtests before ~2018 are dominated by
survivorship bias. Use 2018+ (>=81% coverage) with the gap disclosed, or
use ETFs, which do not have this problem, for short-horizon research.
