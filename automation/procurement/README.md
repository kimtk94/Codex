# G2B Procurement Intelligence

Status: live service notice and award lookup verified; 2026 baseline coverage through December 7 and partial 2025 historical coverage. The dataset is not exhaustive. Google Drive CURRENT.json is authoritative; do not use stale PC copies.

## Drive-first batch operation

See [DRIVE_STORAGE.md](DRIVE_STORAGE.md). Use `g2b_drive_batch.py` with an explicitly named temporary workspace, authorized Drive folder and local transfer key directory. Pass completed collection run IDs using repeated `--run` arguments. `--attachments` selects up to 10 high-priority specification files. The batch rebuilds notice/award joins, scope, intelligence and planning outputs before publication. Publish only one batch at a time; remove disposable workspace only after pointer readback. No persistent TH PC backup is required.

`g2b_batch_plan.py` builds independent historical, extended-keyword and goods search queues, specification review priorities and award amount quality checks. Queue creation is not API execution. Reserve actual daily quota before dispatch.

## Run

```sh
python automation/procurement/g2b_collector.py --self-test
python automation/procurement/g2b_collector.py --start 2021-01-01 --end 2026-12-08 --plan --broad --kind service --kind goods
python automation/procurement/g2b_collector.py --start 2026-12-01 --end 2026-12-07 --term 유전체 --max-calls 10 --db g2b.sqlite --export candidates.csv
```

Set G2B_API_KEY as a local environment variable or GitHub Actions secret after obtaining authorized API access; never commit credentials. Keep SQLite and exports outside the repository. Default collection is service-only keyword mode; broad mode scans titles and retains all raw responses, but attachment-only candidates need later document processing. Goods/foreign/other operation availability must be verified against live API before backfill. New and corrected notices are retained by payload hash, so candidate version counts are not unique contract counts. Use bid number/order for notice linkage, and separate contract identifiers for actual market totals. Failed/incomplete windows are replayed, not treated as complete. Refresh recent windows explicitly to account for changes.

## Next

1. Live smoke test, confirm response shape, service operation, date bounds, API quota.
2. Verify goods and other operation names; compare keyword and broad scan on a sample month.
3. Backfill 2021 onward with job completeness ledger and incremental overlap.
4. Add award, contract, pre-specification, procurement plan adapters with separately validated schemas.
5. Extract specifications and distinguish production services from equipment, reagents and unrelated manufacturing.
6. Link award/contract records without double-counting modifications; record AM assignment separately from nationwide coverage.
7. Publish only validated aggregates and appropriate access-controlled sales views.

## December 9 operational handoff

- Current production authority remains Google Drive `CURRENT.json`. Collection workers write isolated encrypted artifacts; only one authorized publisher merges and publishes.
- `g2b_live_wave_20261209.py`: 15 shards, 572 planned queries, 723-call ceiling. Verified run 48102386857 completed all 15 shards, 580 requests and 145 pre-merge candidate versions.
- `g2b_live_wave_20261209b.py`: ten additional shards, 233 planned queries, 287-call ceiling; run 48104209218 has a date and prior-usage gate. Do not repeat these shards without checking actual completion coverage and quota.
- `g2b_drive_batch.py --run <notice-run-id> --award-run <award-run-id> --adapter-python <isolated-python> --quota-run <notice-run-id>` integrates results into a fresh verified temporary workspace. Use repeated flags for multiple runs. Only pass completed and allowlisted runs. No persistent PC backup.
- `g2b_award_queue.py` emits a deduplicated, date-aware next-award query queue. Missing/empty results are not failed tenders. `g2b_award_receive.py` imports encrypted award artifacts. A new wave must be based on the current queue, not copied stale IDs.
- `g2b_spec_text.py` and `g2b_spec_candidates.py` produce unverified page/section-linked extraction candidates from PDF/HWP/HWPX. Optional parser dependencies: pypdf 7.2.0 and olefile 0.47, installed into an isolated Python environment. Protected files, unsupported formats and absent text layers are flagged. Review original pages before approving numeric quantities, technology or restrictions; no OCR or automated acceptance.
- `g2b_commercial_review.py` produces evidence-gated price reviews, title-similarity recurrence candidates, and conserved vendor portfolio totals. Do not infer sample-level prices from mixed or unverified quantities.
- Document/award QA corrected YAML install scalar and all 10 cross-platform jobs passed in run 48104055055. Operational publication must be checked separately.
