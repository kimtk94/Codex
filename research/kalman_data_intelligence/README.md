# KALMAN Batch05: input intelligence, ablation and provenance candidate

Stacked on verified Batch04 PR #1378, pinned parent 7c33e4ed4f9501f1699f63880337c87ce19eeedf.
Research-only candidate. No main, central registry, scheduler, production,
broker, live orders, Drive/Neon or credential changes. Scientific HOLD
throughout. No raw vendor prices, raw SEC responses or individual prediction
records are uploaded. Treasury parsed public historical government rates
may be uploaded with source provenance for research reuse.

## Fixed model grid
4 horizons x 2 linear models x 2 windows (3/7 years, final prior year held
out for calibration) x 9 nested/ablation masks = 144 model cells; 1440
annual folds and 432 regime diagnostics. Full 27-feature common support,
price-only and seven drop groups: returns, technical, Kalman, base context,
regime, cross-asset, cross-sectional features. Paired Brier differences
against the identical full-feature forecast set, both pooled and equal-day
weight; no OOS-selected feature promotion. Same daily snapshot across all
Batch05 models. Fixed selected universe of 19 names; IONQ excluded.

16 full-model groups x 4 eligibility cohorts x 3 costs = 192 cells and
1920 separately selected annual summaries. Cohorts: vendor-available,
observed age >=252 daily bars, that age and 20-day median vendor dollar
volume >=20m, then additionally exclude QLD/COIN/MSTR. These are fixed
candidate-universe sensitivity tests, not a survivorship-free dynamic
universe. Vendor start is not legal listing date. Cross-sectional ranks
and model training remain the same; only test-selection support changes.
Selection threshold .55, costs 20/40/80bp, conservative per-symbol
nonoverlap; annual selection restarts in each year so not a reconciliation
of pooled sample. No cash-constrained portfolio returns in this batch.

## Official Treasury
17 annual XML requests, 2010-2026, two bounded workers, one attempt per
year. Missing/invalid year stays HOLD, no imputation. When 2011-2026
coverage passes, 4 horizons x 2 models x 2 windows (3/5 years) x 2 masks
(matched base/full + six rate variables) = 32 models, 320 folds. Strictly
prior calendar-day observed rates, max seven-day age. Yield curve level,
slopes and 20-observation changes. Historical archive not as-published
vintage; no claim of release-time availability. Rates use the official
Treasury XML feed; do not call rates independent stock-close evidence.

## SEC and ALFRED
15 candidate CIKs, annual facts only. SEC fair-access requires a declared
User-Agent with real contact configured by repository owner as
KALMAN_SEC_USER_AGENT; no supplied contact means no automated requests.
One worker, at least 1.1s between requests, stop on 403/429. Join companyfacts
to submissions by accession, matching form, fiscal period, filing date;
require timezone-aware acceptance date. Delayed proxy two calendar days
after max(filed/accepted ET date); not independently proven dissemination.
Do not backdate revisions. Conflicting facts dropped, annual flow duration
checked, current issuer/ticker check and successor identity floor for
GOOGL/AVGO; historical identity not certified. Prepare accounting ratios
and as-of selection; no valuation, quality or growth model claimed complete.
ALFRED import contract selects latest prior vintage, archive not supplied.
No keys or private contact invented. No SEC/FRED features used in models.

## Evidence gates
Compare current symbol-file hashes to verified Batch04 source manifest;
hash difference is not semantic revision. Compare VIX closes with Cboe
when available; independent stock-close certification remains zero.
Offline prospective capture-chain fixtures test timing, pinned hashes,
seal/outcome linkage and external receipt metadata; no new live signals,
no actual external receipt authentication, no fabricated retrospective seal.
Four prior CI validation receipts plus current aggregate form a candidate
research scorecard, not canonical ledger and not integrated trading engine.
