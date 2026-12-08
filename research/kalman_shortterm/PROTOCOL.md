# KALMAN Short-term v1 — pre-registered protocol

Frozen 2026-12-08 KST before any real-data run of this code. Free data only
(owner rule). Research only: no broker, gateway, Neon, Vercel, Drive or LIVE.

## Question

Can causal price features rank next-week relative returns well enough to
beat an equal-weight basket after costs?

## Experiments

| | A (primary): sector ETFs | B (secondary): S&P 500 stocks |
| --- | --- | --- |
| Universe | XLK XLF XLE XLV XLI XLY XLP XLU XLB, plus XLRE/XLC once they have 252 sessions | Point-in-time S&P 500 members (fja05680 file) with free Yahoo prices; exclude the re-entry and late-price-start ticker suspects from the universe audit |
| Data | yfinance adjusted closes from 2000 | yfinance adjusted closes from 2014 |
| Training samples from | 2001 | 2015 |
| Test (walk-forward) | 2010-01 .. latest | 2019-01 .. 2026-08-31 (membership file ends 2026-08-18) |
| Picks | top 3 | top 50 |

Experiment B is biased toward survivors (2019 free price coverage about 84%
of members). Missing members are excluded from both strategy and benchmark;
the result must be read as an upper bound.

## Timing and label

Decision at the last session of each week (close t). Trade at close t+1,
hold to close t+6. Label = log(P[t+6]/P[t+1]) minus the cross-sectional mean
of the same quantity over the eligible universe on that date.

## Features (computed from closes up to t only)

Log returns over 5, 21, 63, 126, 252 sessions; 12-1 momentum (r252 - r21);
21- and 63-session volatility; distance to 252-session high; Kalman slope
(P = 126 and 252, from KALMAN Trend v1) divided by 63-session volatility.
Each feature is also cross-sectionally ranked on each date; models use the
ranks (robust to scale).

## Models and walk-forward

At the first session of each test year Y, fit on all samples whose label
window ends before Y (label purge), then predict every week of Y.
- Ridge regression (alpha = 10) on standardized rank features.
- Histogram gradient boosting (max_iter 200, learning_rate 0.05,
  max_leaf_nodes 15, min_samples_leaf 200, fixed seed).
- **Primary: equal-weight average of the two models' cross-sectional ranks.**
Baselines (no fitting): 12-1 momentum rank; 5-session reversal rank.

## Portfolio

Long-only, equal weight on the top-k predicted names, rebalanced weekly.
Cost on one-way turnover of target weights: 10 bp and 25 bp. Benchmark:
equal weight of all eligible names, no cost (conservative for the strategy).

## Success criteria (per experiment, primary model, all required)

1. Mean weekly Spearman rank IC > 0 with t-stat >= 2.0 over test weeks.
2. Annualized net excess return over the benchmark > 0 at 25 bp.
3. Net excess at 25 bp above the 12-1 momentum baseline's.

All models and both cost levels are reported. No parameter is changed after
seeing test results; a failed criterion rejects the experiment as specified.
