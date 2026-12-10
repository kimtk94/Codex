# KALMAN strategy zoo — protocol (frozen 2026-12-08 KST, before the real-data run)

Owner request: review as many different results as possible, free data only.
Research only: no broker, gateway, Neon, Vercel, Drive or LIVE.

## Data (free, built each run, never committed)

yfinance adjusted closes from 2000: SPY QQQ IWM EFA EEM TLT IEF SHY AGG LQD
HYG GLD DBC VNQ and sector SPDRs XLK XLF XLE XLV XLI XLY XLP XLU XLB XLRE XLC.
Market-priced macro series (never revised, so point-in-time): ^IRX (13-week
T-bill), ^TNX (10-year yield), ^VIX. Cash earns the prior close's ^IRX.
An asset is usable only after 252 observed sessions.

## Strategies (38, all parameters fixed in code before the run)

Static mixes (6), risk parity (2), SPY volatility targeting (2), Kalman/SMA
trend books (9), single-asset trend switches (4), dual momentum GEM (2),
sector momentum rotation (4), market-based macro regimes: curve, credit,
VIX, combined (4), seasonality: sell-in-May, turn-of-month (2), blends of
trend with sectors / dual momentum / macro+risk parity (3).

## Evaluation

Monthly decisions (turn-of-month: daily), trade at next close, cost on
turnover 10 and 25 bp, 2010-01 to latest; sub-periods 2010-2019 and
2020-2026. For every strategy: CAGR, vol, Sharpe, max drawdown, Calmar,
turnover, deflated Sharpe ratio across all 38 trials, and the v1 criteria
(Sharpe > SPY, max DD within 60% of SPY, CAGR >= SPY - 4 pp, both at 25 bp).

Multiple testing: White-style reality check (centred circular 6-month block
bootstrap, 5,000 draws) on monthly excess over SPY, raw and vol-matched.
A strategy is called "robust" only if it passes the v1 criteria, has DSR
>= 0.95, and Sharpe beats SPY in both sub-periods. Everything is reported;
nothing is re-tuned after the run.

Honest caveat: many of these strategies are well known from 2010-2026
commentary, so some selection-by-reputation bias remains.
