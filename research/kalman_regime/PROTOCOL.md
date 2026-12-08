# KALMAN cluster + regime study — protocol (frozen 2026-12-08 KST, before the real-data run)

Owner direction: assets that move together may get their own grouped model,
and regime judgement is required. Free data only; research only (no broker,
gateway, Neon, Vercel, Drive or LIVE). Every quantity at decision date t uses
data up to t only; tests enforce this.

## Universe and data
SPY QQQ IWM EFA EEM TLT IEF LQD HYG GLD DBC VNQ + sector SPDRs (XLRE/XLC once
eligible). SHY excluded (cash is the T-bill). Market-priced macro: ^IRX,
^TNX, ^VIX (never revised). An asset needs 504 observed sessions to enter.

## Clusters (point-in-time, monthly)
Trailing 756-session daily log-return correlation; distance sqrt((1-rho)/2);
average-linkage hierarchical clustering cut at distance 0.5 (rho ~ 0.5).
Cluster index = equal-weight daily log return of its members. A cluster is
"risk" if its trailing 252-session beta to SPY > 0.5, else "defensive".

## Regime models
- RULE (4 states): SPY Kalman-252 slope sign x stress (VIX 20-day mean above
  its 252-day median).
- HMM2 / HMM3: Gaussian HMM (diagonal) on SPY daily log return, log 21-day
  realised vol, 21-day change of log(LQD/IEF), and 10y-3m curve. Refit each
  January on the trailing 10 years ending the prior December (features
  standardised on that window only); states ordered by mean realised vol.
  Only forward-filtered probabilities are used (no smoothing).

## Strategies (all monthly, trade next close, vol target 10%, gross <= 1)
S1 hrp_all: hierarchical risk parity over all eligible assets.
S2 hrp_cluster_trend: S2 = S1 restricted to clusters whose index has a
   positive Kalman-252 slope.
S3/S4/S5: S2 with regime scaling of risk clusters (RULE: up-calm 1.0,
   up-stress 0.6, down-calm 0.5, down-stress 0.2; HMM2: 1 - p_high;
   HMM3: 1 - p_high - 0.5 p_mid). Removed weight goes to positive-trend
   defensive assets by inverse vol, else T-bill.
S6/S7 learned regime allocation (RULE / HMM2): in the current regime, keep
   clusters whose mean daily return on past days of the same regime is
   positive (needs >= 60 such days, else keep), then HRP + vol target.
S8 trend_kalman252_core4 (v1) with HMM2 scaling of SPY/QQQ.
Baselines: SPY, trend_kalman252_core4, combo_trend_macro_riskparity.

## Evaluation
2010-01 .. latest, 10 and 25 bp, sub-periods 2010-2019 / 2020-2026; v1
criteria; DSR; reality check (vol-matched, vs SPY) across S1-S8.
Regime value test: S3/S4/S5 must have higher Sharpe AND shallower max DD
than S2 in both sub-periods. Regime diagnostics: next-21-session SPY return
and volatility by regime at each month end (out-of-sample), and share of
risk-off months around 2020-03 and 2022.
