# KALMAN-X batch 2 — KX05 residual mean reversion, KX01 DFM risk model

Frozen 2026-12-09 KST, before any run.

- **Holdout contract:** same as batch 1. Development is 2010-01 to latest; holdout is 2003-07 to 2009-12. A module passes only if it passes in both periods.
- **Data:** free data only (yfinance).
- **Scope:** research only. No orders, broker, gateway, Neon, Vercel, Drive or LIVE.

## KX05 — sector residual mean reversion (Avellaneda–Lee style, single market factor)

**Universe:** XLK XLF XLE XLV XLI XLY XLP XLU XLB (listed 1998). XLRE and XLC are excluded because of their short history. Hedge: SPY.

**Daily, at each close t, for each sector i, using only the trailing 60 sessions up to t:**

1. Regress the sector's daily log return on SPY's: r_i = α + β·r_SPY + ε.
2. Build the cumulative residual X_k = Σ ε over the window, and fit an AR(1): X_{k+1} = a + b·X_k + η.
3. The signal is valid only if 0 < b < exp(−252/30·ln2/252), i.e. the half-life is under 30 sessions.
4. Compute m = a/(1−b), σ_eq = sd(η)/√(1−b²) and s = (X_t − m)/σ_eq.

**Positions (Avellaneda–Lee thresholds, fixed)**
- Open long when s < −1.25; open short when s > +1.25.
- Close a long when s > −0.50; close a short when s < +0.50.
- Close any position whose signal becomes invalid.
- Each open position gets sector weight ±1/9, hedged with ∓β/9 in SPY. Net SPY is summed.
- Decision at close t, trade at close t+1, uninvested weight earns T-bill.
- Shorts carry no borrow cost; this is stated as a limitation.

**Pass rule**
- Sharpe ≥ 0.5 at 10 bp in both periods.
- Sharpe > 0 at 25 bp in both periods.
- Additionally reported: an 80% candidate + 20% KX05 blend, monthly rebalanced, vs the candidate.

## KX01 — dynamic factor model (statsmodels DynamicFactorMQ) as a covariance forecaster

**Model**
- Universe: the 14 broad ETFs from batch 1.
- Refit once a year, on the first decision of each year.
- Fit data: standardised daily log returns of the previous 3 calendar years, using assets with full data in that window.
- Specification: 2 global factors, AR(1) factor dynamics, no idiosyncratic AR, EM with maxiter 300.

**Forecasting**
- During the year, the frozen model is extended with new observations (`extend`, standardisation retained). Only filtered states are used.

**At each month-end d**
- The one-step predicted state is T·x(d|d), with covariance T·P(d|d)·Tᵀ + R·Q·Rᵀ.
- The observation covariance forecast is Z·P_pred·Zᵀ + H, rescaled with the training standard deviations.

**Comparison**
- Same dates and the same asset set as `lw`, plus batch-1 `factor_lw` (both on the trailing 252 days).
- Loss: mean daily Gaussian NLL over the next month; GMV realised volatility is reported.

**Fit failures**
- A fit that raises an error, or hits the iteration cap with a convergence warning, is recorded.
- That year then falls back to `lw` and is counted as a failure.

**Pass rule**
- Mean paired NLL vs `lw` < 0 with block-bootstrap one-sided p < 0.10, in both periods.
- Fewer than 20% of yearly fits fail.

## Clarifications made before the first run (2026-12-09, no results seen)

1. **KX05 Sharpe is measured on excess return over the T-bill.** The backtest credits the T-bill on uninvested capital. For a near market-neutral long/short book that is almost all of the capital, so a raw Sharpe would mostly measure the T-bill. The pass rule above therefore uses (daily return − daily T-bill) for KX05. The 80/20 blend and the candidate are reported both ways.
2. **KX05 s-score at the window end.** Because the regression has an intercept, the in-window residuals sum to zero, so X_t = 0 and s = −m/σ_eq. This is the Avellaneda–Lee construction itself, not a change.
3. **KX01 training assets.** Instead of "full data in the window", each yearly fit uses the assets with at least 252 observations in the 3-year window. Earlier missing values are handled by the Kalman filter. Otherwise the 2003–2006 fits would cover only 2–4 assets, and the holdout could not be tested. A year with fewer than 5 assets that are both trained and eligible is skipped (not counted as a failure).
4. **KX01 fit failure.** A fit counts as failed if it raises, emits a ConvergenceWarning, reaches 300 EM iterations, or gives a non-finite or non-positive-definite forecast.

Everything is reported, and nothing is re-tuned after the run.
