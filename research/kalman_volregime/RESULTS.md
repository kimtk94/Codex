# KALMAN v3 regime volatility forecasting — results (2026-12-09 KST)

CI run [48089864696](https://github.com/kimtk94/Codex/actions/runs/48089864696); 3/3 causality tests; 202 month ends 2010-2026; free data.

## Forecast accuracy (QLIKE, lower is better; DM t vs RV63, negative = better)

| Asset | RV63 | EWMA | HAR | HMM regime |
|---|---:|---:|---:|---:|
| SPY | 0.625 | 0.474 (t -1.58) | **0.458** (t -1.63) | 0.488 (t -1.48) |
| QQQ | 0.500 | 0.386 (t -1.82) | **0.383** (t -1.76) | 0.396 (t -1.76) |
| TLT | 0.215 | 0.202 | **0.196** | 0.233 (worse) |
| GLD | 0.319 | 0.307 | **0.302** | 0.375 (worse) |
| IEF | 0.190 | 0.189 | **0.179** | 0.251 (worse, t +2.3) |

## Strategies (10 bp)

| Risk model | Trend book Sharpe / MDD | Blend (#1) Sharpe / MDD | SPY vol target Sharpe / MDD |
|---|---|---|---|
| RV63 (current) | 1.01 / -15.6% | 1.09 / -18.8% | 0.78 / -24.0% |
| EWMA | 1.05 / -14.4% | **1.11** / -18.5% | 0.85 / -17.3% |
| HAR | 1.05 / **-13.9%** | 1.10 / -18.8% | 0.85 / -16.4% |
| HMM regime | 0.97 / -14.9% | 1.07 / -18.8% | 0.82 / -17.5% |

Sub-periods: EWMA and HAR beat RV63 in both 2010-2019 and 2020-2026 for the
trend book (1.12/1.10 vs 1.08; 0.98/0.98 vs 0.95).

## Verdict: HMM hypothesis REJECTED

- HMM regime forecasts beat RV63 for SPY/QQQ but not significantly
  (t -1.48), and were worse than RV63 for bonds and gold (the HMM is
  built on equity features).
- The trend book with HMM vols had lower Sharpe than with RV63 in both
  sub-periods.
- Simple fast estimators (EWMA, HAR) were the best forecasters for every
  asset and improved every strategy slightly, but not with statistical
  significance (|t| < 2). Treat as a reasonable engineering default, not a
  proven edge.
