# KALMAN Trend v2 — point-in-time walk-forward results (2026-12-08 KST)

CI run [48076560202](https://github.com/kimtk94/Codex/actions/runs/48076560202), 13/13 offline tests pass.

## Dataset QC (built in CI, not committed)

13 ETFs on 5,769 SPY sessions (2004-01-02 .. 2026-12-07): all PASS, zero
session gaps, zero daily moves > 25%. Late listings respected: GLD 2004-11,
VNQ 2004-09, DBC 2006-02, HYG 2007-04. T-bill (^IRX): WARN_GAPS (a few
missing yields carried forward from the prior session).

## Stitched out-of-sample 2010-02 .. 2026-12 (10 bp)

| Strategy | CAGR | Sharpe | Max DD |
| --- | ---: | ---: | ---: |
| **H2 walk-forward selection** | 7.2% | 0.84 | -15.6% |
| H2 at 25 bp | 7.7% | 0.88 | -15.7% |
| v1 fixed params + T-bill cash | 10.0% | 1.03 | -15.6% |
| SPY buy & hold | 13.9% | 0.84 | -33.7% |
| Equal weight core4 | 11.1% | 1.05 | -25.5% |
| 60/40 SPY/TLT | 9.7% | 0.96 | -27.6% |

Sub-periods (H2, 10 bp): 2010-2019 CAGR 5.1%, Sharpe 0.77; 2020-2026 CAGR
10.3%, Sharpe 0.95.

## Pre-registered criteria: **H2 REJECTED**

Sharpe > SPY: FAIL (0.842 vs 0.844). Max DD within 60% of SPY: PASS.
CAGR >= SPY - 4 pp: FAIL (7.2% vs 9.9%). 25 bp Sharpe: PASS. 25 bp DD: PASS.

## What this teaches

1. **Re-selecting parameters each year from trailing Sharpe hurt.** It did
   worse than simply keeping the v1 parameters fixed (Sharpe 0.84 vs 1.03).
   The selected model kept chasing the recent winner; the 10 bp and 25 bp
   runs even picked different paths, a sign the ranking is mostly noise.
2. **The 13-ETF universe did not help.** Selection preferred ext13 in
   2010-2014 then abandoned it; core4 dominated after 2015.
3. **Fixed v1 with T-bill cash meets all five numeric criteria on
   2010-2026** (CAGR gap 3.9 pp, Sharpe 1.03 > 0.84, DD 46% of SPY). Its
   parameters were frozen before any data, but adding T-bill cash was
   decided after the v1 holdout, so this is a strong candidate, not a
   clean pass.

Selection log (one pick per year) is in the CI report. Note: the CI report's
`runner_up` field showed the selected id when candidates tied (vol target
capped at 100% gross makes some candidates identical); fixed after this run,
results unaffected.
