# Frozen Bull expected-return risk budgets — research only

2026-12-02 actual authorized NGKR-SAL-TH isolated Windows standard PyArrow replay, exit 0 (140.07s). Frozen source 06c66c0fea6de93eeb581ce856d648d24c0ff942, 187 pinned payload members, 59,150 close-lineage checks, 727 sessions; original 60 model fits and 13,120 Bull eligible observations, 1,200 raw Logistic candidates. Prior #1291 independent run 46868430544 passed all 4 workflows; artifact 15596379548 inner report SHA256 e30ae3af0cc5ec8caeea9322eab89d6aa8ac6cf1d23a3709ee0a7eade13a7b6e. All 276 prior local and independent return/MDD/exposure metrics and fill counts equal, max error zero. Actual new report SHA256 7bf8aea8e844e4b3ff1e58346d96a7c56c44cb3153de87f00c0b5b3a444fbadf. Local script SHA256 83192f45f6aadeb5f9f56a22defcf712287d828b9764e361b8e63eb0419f5d85 (remote newline convention and isolated local import fallback; repo uses pinned sibling module).

120 rows: 2 cohorts x 2 caps x 3 costs x (9 fixed executable simulation arms + 1 retrospective descriptive exposure-match diagnostic). 24/24 baseline prior metric comparisons pass; 24 original ledger reconciliations, max absolute equity/fill PnL error 8.73115e-10 dollars. Twelve exact historical mean close-exposure matches max absolute exposure error 9.606e-8. No leverage; next-open/fourth-close, no close funding same open; original Bear signals/priority fixed. Fixed controls: half both sleeves, half Bull only, as-of NATR14 volatility reduction min(1, prior mature Bull training median/current NATR), extra nominal cost threshold max(0,(cost-20)/10000) applied before candidate nonoverlap, four-name NVDA/AMD/AVGO/MU count cap max(1,floor(cap/2)) on Bull entries, and combinations. No sector claims beyond these four names. Original Bear sizing preserved except half-all and retrospective match controls; competition for open slots can change Bear fills. Models frozen at nominal 20bp labels; cost-aware arms change admission, not training or label convention. Six paired 20-session circular-block historical contrasts, 60,000 draws.

PRIMARY16 POS5, percent total return 20/40/80bp and 20bp close MDD:
- ORIGINAL 45.928/27.785/-1.989; -17.214.
- EV 144.650/85.327/6.358; -25.254.
- HALF_ALL 60.211/39.329/5.424; -13.420.
- HALF_BULL 79.537/54.900/15.357; -13.666.
- VOL_BULL 70.869/39.011/-7.959; -17.276.
- COST_BULL 144.650/47.765/37.425; -25.254.
- COST_VOL_BULL 70.869/31.957/24.083; -17.276.
- SEMI_CAP_BULL 117.688/65.486/-4.355; -21.536.
- COST_VOL_SEMI_BULL 60.818/24.356/11.341; -16.241.
- MATCH_EXPOSURE_DIAGNOSTIC 56.809/37.294/5.274; -12.810.

HALF_BULL higher historical return than ORIGINAL in 12/12 settings, positive in 11/12, lower MDD magnitude than full EV in 12/12. PRIMARY16 POS5 at 20bp mean exposure30.400% vs57.257% full EV, Sharpe1.422 vs1.351, 696 fills unchanged, fees20948.93 vs49525.08 dollars. At 80bp COST_VOL_BULL has positive total return across all four cohort/cap settings (22.179,32.250,31.387,24.083%) with MDD -21.246,-20.890,-19.344,-14.783%; PRIMARY16 POS5 431 vs696 fills and 23.114 vs57.247% mean exposure. PRIMARY16 POS5 2026 partial year -1.778% under COST_VOL_BULL at80bp. Four-name exposure share rises from 35.978% to40.102% under this high-cost arm despite volatility scaling; cap reduces to32.349% but lowers historical total return to11.341%. Different cost assumptions induce different signal sets; not a single invariant cost stress. No threshold optimization or selection.

Matched mean exposure 20bp PRIMARY16 POS5 27.374481% original vs27.374475% EV scaled at .4760475, return difference +10.881pp vs unmatched +98.722pp. Historical paired block interval [-85.481,+79.087]pp, nonpositive38.27%; half-Bull minus original interval [-48.792,+109.875]pp. Retrospective outcome-dependent scaling is a descriptive decomposition, never a deployable policy; turnover, daily exposure, risk differ. Prior 2025 concentration remains important. Source/PIT/listing HOLD, no prospective holdout, no promotion. Next matched turnover/risk benchmarks, costs, frozen validation and source gates. No #1078 change, main merge, production or scheduled writes, broker or LIVE changes. Child of #1291, independent PR CI pending.
