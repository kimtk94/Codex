# KALMAN cluster + regime study — results (2026-12-08 KST)

CI run [48088479316](https://github.com/kimtk94/Codex/actions/runs/48088479316); 5/5 causality tests; free data; 2010-01 .. 2026-12, 10 bp.

| Strategy | CAGR | Vol | Sharpe | Max DD | Sharpe 10-19 | Sharpe 20-26 | Robust |
|---|---:|---:|---:|---:|---:|---:|:---:|
| B: trend + macro + risk parity (zoo #1) | 10.2% | 9.3% | 1.09 | -18.8% | 1.24 | 0.94 | yes |
| B: v1 Kalman trend core4 | 9.8% | 9.7% | 1.01 | -15.6% | 1.08 | 0.95 | yes |
| S8 v1 + HMM2 scaling | 7.6% | 8.6% | 0.90 | -14.1% | 0.90 | 0.90 | |
| B: SPY | 13.7% | 17.1% | 0.83 | -33.7% | 0.93 | 0.75 | |
| S6 learned allocation by RULE regime | 4.9% | 6.4% | 0.79 | -17.9% | 1.26 | 0.41 | |
| S1 HRP all assets | 5.0% | 6.6% | 0.77 | -19.1% | 1.32 | 0.38 | |
| S7 learned allocation by HMM2 regime | 4.6% | 6.8% | 0.70 | -19.4% | 1.13 | 0.36 | |
| S5 cluster-trend HRP + HMM3 scaling | 4.2% | 7.1% | 0.62 | -16.4% | 0.88 | 0.35 | |
| S4 cluster-trend HRP + HMM2 scaling | 4.2% | 7.3% | 0.60 | -16.9% | 0.79 | 0.40 | |
| S3 cluster-trend HRP + RULE scaling | 3.9% | 6.9% | 0.58 | -16.1% | 0.85 | 0.31 | |
| S2 cluster-trend HRP | 3.7% | 7.3% | 0.53 | -18.5% | 0.90 | 0.15 | |

Reality check (vol-matched, S1-S8 vs SPY): best p = 0.76. Regime scaling
raised S2's Sharpe in both sub-periods but did not reduce its drawdown in
both, so the pre-registered "regime adds value" test fails for S3, S4, S5.

## Regime diagnostics (out-of-sample month ends, next 21 sessions of SPY)

| Regime | Months | Mean fwd return | Fwd realised vol | Worst |
|---|---:|---:|---:|---:|
| RULE up-calm | 101 | +0.98% | 12% | -8.6% |
| RULE up-stress | 65 | +0.83% | 15% | -16.1% |
| RULE down-calm | 6 | +0.42% | 16% | -7.1% |
| RULE down-stress | 30 | **+2.87%** | **22%** | -9.1% |
| HMM2 calm | 122 | +0.75% | 12% | -8.6% |
| HMM2 stressed | 80 | **+1.87%** | **18%** | -16.1% |
| HMM3 calm / mid / stressed | 81 / 82 / 39 | +0.69% / +0.90% / **+2.85%** | 12% / 15% / **20%** | |

Risk-off share: 2020-02..04 RULE 67%, HMM2 100%, HMM3 100%; 2022 RULE 92%,
HMM2 100%, HMM3 17%.

## What this teaches

1. The regime models do detect stress: they flagged 2020 and (RULE/HMM2)
   2022, and stressed regimes predict much higher next-month volatility.
2. But stressed regimes were followed by HIGHER average returns (rebounds).
   Cutting equity in stress therefore removed rebounds and lowered returns.
   Regimes carry volatility information, not direction information.
3. HRP over 20+ ETFs is bond-heavy (vol 6-7%) and, with no leverage, cannot
   reach the 10% vol target; it lost badly to simple trend in 2020-2026.
4. Grouping by correlation produced sensible clusters, but cluster-level
   trend + HRP was worse than the plain core4 Kalman trend book.
5. Nothing here beat the two robust baselines.
