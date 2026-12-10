# KALMAN strategy zoo — results (2026-12-08 KST)

CI run [48084628884](https://github.com/kimtk94/Codex/actions/runs/48084628884); 5/5 offline tests; 38 strategies, 202 full months (2010-02 .. 2026-11), free data only.
An earlier run (48083986344) silently lost EFA to a vendor cache lock; the loader now fails closed on any empty symbol and that run is discarded.

## All strategies, 2010-2026, 10 bp (sorted by Sharpe)

| Strategy | CAGR | Vol | Sharpe | Max DD | Turnover/yr | Sharpe 25bp | Sharpe 10-19 | Sharpe 20-26 | DSR | v1 criteria |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|:---:|
| combo_trend_macro_riskparity | 10.2% | 9.3% | 1.09 | -18.8% | 2.2 | 1.05 | 1.24 | 0.94 | 0.999 | PASS |
| riskparity_core4 | 10.7% | 9.8% | 1.08 | -24.5% | 1.0 | 1.07 | 1.38 | 0.86 | 0.998 |  |
| static_ew_core4 | 11.0% | 10.6% | 1.04 | -25.5% | 0.3 | 1.03 | 1.32 | 0.84 | 0.996 |  |
| trend_kalman504_core4 | 10.3% | 10.1% | 1.02 | -17.4% | 2.3 | 0.99 | 1.13 | 0.91 | 0.998 | PASS |
| trend_kalman252_core4 | 9.8% | 9.7% | 1.02 | -15.6% | 2.9 | 0.97 | 1.08 | 0.95 | 0.999 | PASS |
| trend_kalman252_core4_vt12 | 10.4% | 10.6% | 0.98 | -15.6% | 3.1 | 0.94 | 1.03 | 0.93 | 0.998 | PASS |
| static_60_40_ief | 9.5% | 9.8% | 0.97 | -21.2% | 0.2 | 0.97 | 1.26 | 0.74 | 0.995 |  |
| static_60_40_tlt | 9.7% | 10.2% | 0.96 | -27.6% | 0.3 | 0.95 | 1.47 | 0.58 | 0.988 |  |
| static_permanent | 6.7% | 7.2% | 0.93 | -18.7% | 0.3 | 0.93 | 1.14 | 0.77 | 0.980 |  |
| trend_kalman126_core4 | 8.8% | 9.9% | 0.90 | -17.1% | 5.1 | 0.82 | 0.89 | 0.91 | 0.995 |  |
| macro_combo | 9.8% | 11.4% | 0.88 | -23.7% | 3.2 | 0.84 | 0.98 | 0.76 | 0.988 |  |
| static_allweather | 6.7% | 8.0% | 0.86 | -23.6% | 0.3 | 0.85 | 1.28 | 0.52 | 0.963 |  |
| combo_trend_plus_sectors | 8.9% | 10.9% | 0.84 | -13.7% | 5.2 | 0.76 | 0.83 | 0.84 | 0.991 |  |
| static_spy | 13.7% | 17.1% | 0.83 | -33.7% | 0.0 | 0.83 | 0.93 | 0.75 | 0.987 |  |
| trend_sma210_core4 | 7.9% | 9.8% | 0.83 | -17.1% | 3.8 | 0.77 | 0.85 | 0.80 | 0.982 |  |
| macro_credit | 10.2% | 12.8% | 0.82 | -30.9% | 3.7 | 0.78 | 0.91 | 0.76 | 0.984 |  |
| macro_curve | 11.7% | 15.4% | 0.80 | -26.5% | 0.9 | 0.79 | 0.89 | 0.69 | 0.976 |  |
| combo_trend_plus_dualmom | 9.0% | 11.7% | 0.80 | -23.3% | 3.2 | 0.75 | 0.82 | 0.78 | 0.984 |  |
| riskparity_ext13 | 3.5% | 4.5% | 0.79 | -14.9% | 0.9 | 0.76 | 1.24 | 0.51 | 0.929 |  |
| voltarget_spy_10 | 8.7% | 11.5% | 0.78 | -24.0% | 1.1 | 0.77 | 0.86 | 0.69 | 0.979 |  |
| voltarget_spy_15 | 10.9% | 14.9% | 0.77 | -31.6% | 0.6 | 0.77 | 0.88 | 0.66 | 0.979 |  |
| trend_kalman252_ext13 | 4.1% | 5.5% | 0.77 | -11.3% | 3.4 | 0.67 | 0.94 | 0.64 | 0.986 |  |
| sector_top5_12_1 | 11.8% | 16.6% | 0.76 | -32.3% | 3.5 | 0.72 | 0.77 | 0.75 | 0.977 |  |
| switch_qqq_kalman252_ief | 12.2% | 17.9% | 0.73 | -29.9% | 2.7 | 0.71 | 0.92 | 0.55 | 0.974 |  |
| switch_spy_sma210_ief | 9.0% | 13.4% | 0.71 | -31.5% | 3.3 | 0.68 | 0.77 | 0.65 | 0.948 |  |
| sector_top3_12_1 | 11.5% | 17.6% | 0.71 | -31.3% | 5.3 | 0.66 | 0.70 | 0.72 | 0.963 |  |
| switch_spy_sma210_cash | 8.3% | 12.9% | 0.68 | -26.5% | 1.7 | 0.66 | 0.68 | 0.69 | 0.934 |  |
| sector_top3_6m | 10.5% | 17.0% | 0.67 | -29.0% | 7.4 | 0.61 | 0.73 | 0.63 | 0.940 |  |
| season_sell_in_may | 8.6% | 13.7% | 0.67 | -33.7% | 4.0 | 0.63 | 1.21 | 0.24 | 0.947 |  |
| trend_kalman504_ext13 | 3.0% | 5.0% | 0.62 | -14.5% | 2.0 | 0.56 | 0.96 | 0.41 | 0.904 |  |
| switch_spy_kalman252_ief | 8.2% | 14.5% | 0.62 | -33.7% | 2.1 | 0.59 | 0.80 | 0.42 | 0.912 |  |
| macro_vix | 6.8% | 11.9% | 0.61 | -22.6% | 5.6 | 0.54 | 0.70 | 0.48 | 0.880 |  |
| trend_sma210_ext13 | 3.0% | 5.1% | 0.60 | -15.1% | 4.1 | 0.48 | 0.94 | 0.32 | 0.920 |  |
| trend_kalman126_ext13 | 3.4% | 5.9% | 0.60 | -18.5% | 6.4 | 0.43 | 0.79 | 0.45 | 0.858 |  |
| sector_top3_12_1_filter | 7.7% | 14.3% | 0.59 | -24.9% | 7.4 | 0.51 | 0.57 | 0.61 | 0.892 |  |
| dualmom_gem_12m | 7.8% | 16.2% | 0.55 | -33.7% | 3.5 | 0.51 | 0.54 | 0.56 | 0.840 |  |
| dualmom_gem_6m | 5.2% | 14.4% | 0.43 | -33.7% | 5.6 | 0.37 | 0.55 | 0.30 | 0.648 |  |
| season_turn_of_month | 2.3% | 7.3% | 0.35 | -17.1% | 24.1 | -0.15 | 0.15 | 0.59 | 0.405 |  |

## Multiple testing

- Reality check on raw monthly excess over SPY: best p = 0.9998 (no strategy beats SPY's raw return).
- Reality check on vol-matched excess over SPY: best p = 0.5539 (max t 1.53). **No strategy beats SPY on a risk-adjusted basis with statistical significance** after accounting for 37 alternatives.
- DSR here tests Sharpe > 0 after 38 trials; it is high for most diversified books and does not by itself mean they beat SPY.

## Robust set (pre-registered rule: v1 criteria + DSR >= 0.95 + Sharpe above SPY in both sub-periods)

combo_trend_macro_riskparity, trend_kalman252_core4, trend_kalman504_core4, trend_kalman252_core4_vt12.

All four share the Kalman trend book on SPY/QQQ/TLT/GLD. Their edge is drawdown control (about -16% to -19% vs SPY -34%) at a similar or slightly higher Sharpe, not a proven higher risk-adjusted return.

## Other lessons

- Static diversification (equal-weight core4, risk parity) had the best 2010-2019 Sharpe but drew down 25% in 2022; trend filtering is what cut 2020-2026 drawdowns.
- Kalman trend beat the SMA-210 version of the same book at every setting; slow (252/504) beat fast (126).
- Adding more ETFs (ext13) hurt: inverse-vol weighting piles into SHY.
- Dual momentum, sector rotation, VIX timing, sell-in-May and turn-of-month all underperformed SPY risk-adjusted in 2010-2026.
- Market-priced macro signals alone did not help much, but as one third of a blend with trend and risk parity they produced the highest Sharpe (1.09) with -18.8% max DD.
- Correlation of trend_kalman252_core4 monthly returns: SPY 0.55, macro_combo 0.65, risk parity 0.77.
