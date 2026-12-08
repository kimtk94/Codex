# G2B Procurement Intelligence

Status: offline prototype; live API access and endpoint/field validation pending. Do not claim exhaustive coverage.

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
