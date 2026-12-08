# KALMAN v3: regime as a volatility forecaster — protocol (frozen 2026-12-09 KST, before the real-data run)

Origin disclosure: this idea came AFTER seeing the cluster + regime results
(stress regimes predict higher volatility but higher, not lower, returns).
It is therefore a follow-up hypothesis, not an independent discovery; any
pass is weaker evidence than a pass of a design frozen before seeing data.
Free data only; research only; no broker, gateway, Neon, Vercel, Drive, LIVE.

## Forecasters (per asset, next-21-session daily variance, data up to t only)
- RV63: sample variance of the last 63 daily log returns (current method).
- EWMA: RiskMetrics, lambda 0.94.
- HAR (fixed weights): 0.2 RV5 + 0.3 RV21 + 0.5 RV63.
- HMM: sum over states s of p_s(t) * var_s, where p is the forward-filtered
  HMM2 probability (models from kalman_regime, refit each January on the prior
  10 years) and var_s is the asset's mean squared daily return over the past
  10 years on days whose previous-close filtered state was s (>= 60 days,
  else RV63).

## Forecast test (month ends 2010-01 .. latest, assets SPY QQQ TLT GLD IEF)
QLIKE loss vs realised variance of the next 21 sessions. Diebold-Mariano
t-statistic of loss differences versus RV63 (non-overlapping months).
Pass: HMM mean QLIKE below RV63 with DM t <= -2 for SPY.

## Strategies (same signals as before; only the risk model changes)
For each forecaster F: (1) v1 Kalman-252 trend book on SPY/QQQ/TLT/GLD with
inverse-F-vol weights and 10% vol target using F vols and the trailing
63-session correlation; (2) SPY 10% vol target; (3) the zoo #1 blend =
1/3 trend(F) + 1/3 macro_combo + 1/3 risk parity core4 (inverse F vol).
Monthly, trade next close, gross <= 1, T-bill cash, 10 and 25 bp.

Pass: trend book with HMM has higher Sharpe than with RV63 in both
2010-2019 and 2020-2026, and full-period max DD no more than 1 pp deeper.
All 12 strategies and all forecasters are reported.
