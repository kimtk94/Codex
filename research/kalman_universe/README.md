# Free point-in-time S&P 500 universe (research only)

Owner rule: free data only. `universe.py` rebuilds historical S&P 500
membership from the MIT-licensed fja05680/sp500 change file, cross-checks
the latest list against Wikipedia, and measures how much of each year's
member universe still has free Yahoo prices. The uncovered share is the
survivorship gap that any single-stock backtest on free data must disclose.
No raw prices are committed. No broker, Neon, Vercel, Drive or LIVE access.
