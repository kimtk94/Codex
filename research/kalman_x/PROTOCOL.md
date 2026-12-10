# KALMAN-X batch 1 — risk models (KX03), factor momentum (KX04), 2002–2009 holdout

Frozen 2026-12-09 KST, before any run. It follows the reviewed KALMAN-X master plan, narrowed to three items.
Research only: no orders, broker, gateway, Neon, Vercel, Drive or LIVE. Free data (yfinance) only.

## Periods (holdout contract)

**Development: 2010-01 to latest.** Every earlier study in PR #1402 used this period, so it is already "seen".

**Holdout: 2003-07-01 to 2009-12-31.** No earlier study evaluated performance here; the window was only used as warm-up history.

**Rules**
- Decision rules below are fixed now.
- The holdout is computed in the same run but never used to choose anything.
- A module passes only if it meets its criterion in **both** periods.
- The existing candidate (trend + macro + risk parity, unchanged) is also reported on the holdout, for the first time.

**Asset availability**
- An asset is eligible only after 252 observed sessions.
- Inside the holdout this means GLD from 2005-11, HYG from 2008-04, and so on.
- The macro credit signal defaults to "on" until HYG has 200 sessions, exactly as the existing code does.

## KX03 — covariance forecasting

**Universe and timing**
- Universe: the 14 broad ETFs plus 11 sector SPDRs from the zoo, each when eligible.
- Decision at each month-end close.
- Forecasts use only the trailing 252 sessions up to and including the decision date.

**Models**

| name | definition |
|---|---|
| sample | sample covariance, 252 days |
| ewma | RiskMetrics EWMA, λ = 0.97 |
| lw | Ledoit–Wolf linear shrinkage, 252 days (baseline) |
| factor_diag | 3 PCA factors (train window) + diagonal residual variance |
| factor_lw | 3 PCA factors + Ledoit–Wolf residual covariance |
| blend | ½ lw + ½ factor_lw |

All forecasts get an eigenvalue floor of 1e-8; the number of repairs is reported.

**Losses**, on the next-month daily returns (from the session after the decision to the next decision):

1. Statistical: mean daily Gaussian NLL, 0.5·(log det Σ + rᵀΣ⁻¹r), compared with lw on the same date (paired).
2. Economic: out-of-sample realised volatility of the unconstrained global minimum-variance portfolio (weights sum to 1), and of the long-only ERC portfolio on CORE4 (SPY QQQ TLT GLD).

**KX03 pass rule.** A model passes only if all three hold:
- its mean paired NLL difference vs lw is < 0 in both periods;
- its block-bootstrap (6-month blocks) one-sided p < 0.10 in both periods;
- its GMV realised volatility is ≤ lw's in both periods.

**Application to the candidate**
- The risk-parity leg is replaced by long-only ERC on CORE4, using the best passing model, or lw if none passes.
- It is reported as `candidate_erc` vs `candidate`.
- `candidate_erc` is adopted only if its Sharpe is higher in both periods. Otherwise the candidate is unchanged.

## KX04 — factor momentum with a Kalman trend

**Construction at each month-end d**
- PCA on standardised trailing 252-day returns of the eligible broad ETFs (14 assets).
- Factor k's mimicking weights are its loading vector divided by the sum of absolute values (gross 1).
- The sign is aligned so the SPY loading of factor 1 is positive.
- Factors 2 and 3 are aligned to the previous month's loadings by the sign of their inner product.
- Each factor's trailing 252-day return path is computed with today's weights (no look-ahead).

**Signals per factor**
- `fm12`: trailing 252-day factor return > 0.
- `fmk`: Kalman slope (cutoff 252, the same filter as the trend book) of the cumulative factor return > 0.

**Portfolio**
- Equal risk budget over the factors whose signal is on.
- Long the factor-mimicking weights, which may be negative, i.e. shorts.
- Scaled to a 10% ex-ante vol using lw covariance, with gross ≤ 2.
- Monthly rebalancing at 10 bp; shorts carry no borrow cost, which is stated as a limitation.
- Compared with `trend_kalman252_ext13` (asset-level Kalman trend, same assets, long-only) and with a vol-matched SPY.

**KX04 pass rule**
- `fmk` Sharpe exceeds both `fm12` and `trend_kalman252_ext13` in both periods.
- The paired monthly difference vs `trend_kalman252_ext13` has bootstrap one-sided p < 0.10 in the development period.

## Reporting

Everything is reported, including failures and repair counts. Nothing is re-tuned after the run.

## Implementation fix (2026-12-09, after the first run; rules unchanged)

**What went wrong in run 48201578057**
- The ERC function used a fixed-point update w ∝ 1/(Σw).
- It can return negative weights when correlations are negative: for a stock/bond matrix it gave TLT −28%.
- So it was not the long-only ERC the protocol specifies.

**The fix**
- Replaced with cyclical coordinate descent on min ½w'Σw − Σ b·log w. This guarantees positive weights.
- A test with negative correlations was added.

**What is affected**
- Only the ERC-based outputs change: the ERC volatilities and `candidate_erc`.
- The NLL, GMV and KX04 results do not use ERC and are unaffected.
- Both runs are reported.
