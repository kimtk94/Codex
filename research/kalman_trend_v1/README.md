# KALMAN Trend v1 (research only)

Monthly ETF trend-following book: causal Kalman trend slope on SPY/QQQ/TLT/GLD,
inverse-volatility weights, 10% volatility target, no leverage. The full
pre-registered hypothesis, frozen parameters and holdout success criteria are
in [PROTOCOL.md](PROTOCOL.md).

- `strategy.py`: Kalman slope, weights, daily backtest, metrics (pure, offline).
- `run.py`: downloads public adjusted closes and prints a JSON report.
- `STAGE`: `dev` reports 2010-2019 only; `holdout` adds 2020-latest once.
- `test_strategy.py`: offline contracts (causality, no lookahead, costs).

CI: `.github/workflows/kalman-trend-v1.yml` runs on this branch and on PRs.
No broker, gateway, Neon, Vercel, Drive or LIVE access.

Next phase (planned): single-stock short-horizon forecasting, evaluated as an
overlay on this book rather than as a stand-alone high-turnover strategy.
