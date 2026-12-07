# Public Research Batch Engine

This isolated runner handles publicly available research records, not customer data. Do not add contacts, CRM, private links, access tokens, controlled-access patient records, internal rankings or private project mappings. No emails, MR, diagnosis, or clinical inference. A completed adapter is not a completed research study.

- Registry: 40 independent bounded tasks (27 bibliographic metadata records, eight GEO inventories, one paired-expression adapter, four aggregate feasibility calculations). Up to 64 tasks per run; 12 checkpoints per task. The number of checkpoint slots is not the number of scientific analyses completed.
- GitHub Actions: validate registry + offline tests, 4 concurrent matrix jobs, always collect results, missing/duplicate/stale artifact detection, summary JSON/CSV/Markdown and retry list. A blocked data source produces a result, not fabricated evidence. Job limits and byte limits protect public servers. Manual dispatch can select just retry task IDs; no recurring schedule.
- GSE184869: public processed log2(TMM-CPM+1) data only; exact GEO metadata and paired sample headers, 45 pairs, 16,714 gene identifiers; paired t-tests, BH FDR and effects only if gates pass. No TNBC subgroup claims, spatial inference, causal inference or count-model misuse. No individual expression values are uploaded as artifacts. Other GEO series have inventory checks only; no generic DEG for unreviewed formats.
- Literature checks confirm a record identifier and title, not full-text methods, limitations or scientific conclusions. Aggregate calculations use previously transcribed published numbers or explicit scenario assumptions; CP01 remains not run for these jobs. Carrier sample size is recruitment feasibility, not association power.
- CP01–CP12 track source identity, data inventory, download, integrity, matching, QC, candidate analysis, differential analysis, pathways, replication, statistical validity, and interpretation. `not_applicable` and `not_run` are not passes. Pathway analysis, external replication and interpretation are not implemented as automated scientific gates.

## Run locally

```sh
python -m pip install -r automation/public_research_batch/requirements.txt
python -m unittest discover -s automation/public_research_batch -p 'test_*.py' -v
python automation/public_research_batch/engine.py plan --out plan.json
python automation/public_research_batch/engine.py run --id rare-carrier-feasibility --out results/rare-carrier-feasibility
python automation/public_research_batch/engine.py summarize --plan plan.json --input results --out summary
```

For manual retry, pass the comma-separated IDs from `retry_ids.json` as the workflow input. No automatic result merge with a previous run; retain original summary and compare using task hashes. Results expire after 14 days unless separately archived. A network-blocked task is classified explicitly, and a missing artifact makes the summary job fail. Review scientific findings before any external use.

## V2: cumulative resume and actual 10x matrix QC

The registry now includes 48 tasks (up to 256 registered, up to 64 selected per run), with eight independent public 10x sample QC adapters: seven GSE235315 spatial samples and one GSE235449 immune-cell record. These adapters validate sample-series membership, public supplementary URLs, bounded gzip/TAR/Matrix Market data, feature/barcode dimensions, integer count structure and aggregate candidate-gene detection. No image or coordinate analysis, cell-type assignment, donor-level association, differential expression, or claims about H19/VGLL1 states are made by these QC tasks. The immune record is a pooled public record, not a donor-resolved cohort. Missing/ambiguous feature symbols are reported; non-detection is not absence. Raw count matrices and barcode-level measurements are not published in results.

The GSE184869 adapter now uses the small live GEO series record plus a versioned, manually transcribed public sample-title manifest (GEO GSE184869, reviewed in T01), rather than fetching the oversized all-record response. The live 90-GSM membership must exactly match the reviewed manifest, and matrix columns must independently match all 90 titles or GSMs. This checks title-derived pairing, not clinical subgroup labels or individual identities. The manifest is public repository metadata, not private clinical data. Raw sequencing data are controlled access and excluded.

For repeated batches, choose `previous_run_id` in manual dispatch; the runner imports only same-repository artifacts named `research-batch-ledger` (fallback: `research-batch-summary`). `ledger.py` selects new, missing, changed or transient-network tasks, preserves task-identical completed results, and writes a new cumulative ledger. Other blocked, partial and failed tasks enter a manual-review list rather than repeating indefinitely. After correction, bump the affected task revision or explicitly request its ID. A current failed or missing attempt is not hidden by old success. Hashes establish registry-task identity, not scientific validity. **Increment the task `revision` whenever its input, adapter or analysis method changes.** Historical results remain in the prior artifact. Explicit `task_ids` can override retry selection. `batch_limit` bounds each dispatch; remaining pending task IDs are recorded in `deferred_ids.json`. A zero-task plan is valid and skips the matrix. The first V2 PR uses the verified V1 run as a one-time integration fixture; subsequent PRs use an explicit nine-task smoke set, without requiring the old run. Manual full runs remain available. Archive results outside GitHub before 14-day retention expires.

```sh
python automation/public_research_batch/ledger.py plan --previous prior/summary.json --out plan.json
python automation/public_research_batch/ledger.py merge --previous prior/summary.json --previous-run-id 47803879308 --current summary/summary.json --out ledger
```

The 12-checkpoint dashboard must distinguish adapter completion from scientific completion. CP08-CP12 remain unexecuted for sample QC, and CP05 in this adapter only confirms within-file dimensions, not patient matching.
