# OmicsMechanism — research-use interpretation platform (working title)

Status: synthetic technical core tested (OMA-01 to OMA-03). No real-data scientific validation, production deployment, or commercial license clearance yet.

## Product objective
Turn already-processed bulk mRNA-seq results into reproducible pathway and regulator hypotheses with traceable evidence, then add standalone microbiome interpretation and matched host–microbiome integration. An independently implemented alternative workflow, not a clone of any proprietary product or knowledge base. Research use only; no clinical diagnosis or treatment recommendation.

## MVP scope
- Human bulk RNA-seq first: complete signed gene-level statistics (gene ID, log2 fold change, statistic, p, adjusted p), explicit species, contrast direction and tested universe. Optional raw count matrix + sample metadata in a later increment. Do not treat a significant-only DEG list as a complete ranked universe.
- Validate schema, finite numbers, duplicate IDs, ID mapping ambiguity, contrast orientation, coverage and design rank when counts are supplied. Fail closed on invalid input; report mapping losses and unsupported species.
- ORA with explicit tested background and BH correction; preranked enrichment with a full ranking; signed regulator/pathway activity using licensed evidence. Preserve null/negative results, direction and uncertainty. Do not claim observed upstream activity or causal proof.
- Mechanism graph: signed directed edges, species/tissue/context, source ID, source version, evidence type, license status; mark inferred vs observed. Literature claims must link to verified PMID/DOI, contradictory evidence and limitations. LLM never generates numerical results or invented citations.
- Download structured TSV/JSON, human-readable report, network edges and run manifest (input hashes, parameters, tool and data versions, random seed, status). No secret keys in artifacts.

## Microbiome roadmap
- Separate 16S and shotgun inputs; taxonomy/feature counts, sample metadata, sequencing depth, taxonomy version. Alpha/beta diversity, appropriately designed PERMANOVA plus dispersion checks, compositional differential abundance (e.g. ANCOM-BC2/ALDEx2), covariates and multiple testing.
- Functional prediction from 16S is predicted potential, not measured metabolites; shotgun functional profiles are not direct metabolite measurements.
- Integration only for verified matched subjects/timepoints with adequate design, covariate control and multiple-testing correction. Unmatched studies: hypothesis generation only. Keep associations distinct from causal evidence.

## Architecture
Initially local CLI + pure analysis library, deterministic JSON interfaces and tests. Python orchestrates; R/Bioconductor adapters for established methods where appropriate. Versioned local knowledge snapshots, explicit license allowlist, later PostgreSQL and API/UI (FastAPI/TypeScript) only once core works. Do not add hosted services or deployment workflows during bootstrap.
Candidate references: Reactome, GO, OmniPath commercial-filtered resources, CollecTRI/PROGENy, public literature metadata, NCBI Taxonomy. Each resource requires independent license and provenance review before redistribution or commercial use. No proprietary database copying; no restricted-source ingestion by default.

## Validation gates
Synthetic fixtures establish correctness only, never scientific efficacy. Freeze training vs held-out public perturbation datasets; evaluate true regulator recovery, direction, coverage, false positives and comparison with baseline methods under identical conditions. Keep data IDs, checksums, scripts, environment, actual run outputs and failures. No benchmark score until executed. Public-data licenses and redistribution limits must be documented.
User discovery/pilot is independent of scientific validation. No commercial or clinical claims until verified.

See TASK_REGISTRY.json and AGENTS.md for Codex execution. Existing unrelated projects, workflows and production systems are out of scope.

## Local bootstrap execution

Python 3.12.10 tested; standard library only. From this directory run `python -m unittest -v test_engine` (12 tests). To create a synthetic example:

```bash
python -c "import test_engine as t, engine as e; from pathlib import Path; Path('demo_genes.tsv').write_bytes(t.RAW); Path('demo_meta.json').write_bytes(e.canonical(t.META).encode()); Path('demo_sets.json').write_bytes(e.canonical(t.SETS).encode())"
python engine.py --genes demo_genes.tsv --metadata demo_meta.json --gene-sets demo_sets.json --output demo_output
```

Run in a scratch directory or keep generated inputs and outputs untracked. The output directory must not exist. ORA tests all, up and down sets with one joint BH family; zero-overlap and out-of-universe pathways remain in the output. Gene IDs must already use the same declared namespace; external ID mapping and raw count analysis are not implemented. Version 0.2.0 requires an explicit signed statistic type (wald_z, t, or z) and matching effect/statistic signs, including zero. This strict bootstrap contract is for unshrunk effects corresponding to the signed test; other statistics and shrunken/rounded effects require a separately validated adapter. ORA and joint BH use natural-log tails, with log_pvalue/log_padj and explicit float-underflow flags; a numeric zero flagged as underflow is not mathematical zero. Only the project-authored fixture-v1 canonical JSON SHA256 is accepted by CLI ingestion; no external source is approved. The internal pure ORA function is for programmatic computation and does not itself authorize data. See `source_inventory.json` and `evidence/bootstrap_validation.json`. Next: clear source licenses, benchmark runtime and independent public-data validation before activity/network claims.

## External source preflight (offline)

`python source_gate.py` reports the repository-owned policy state. `python -m unittest -v test_source_gate` tests a synthetic positive control and rejection paths. `source_policy.json` contains two metadata-only candidates, zero approved external assets and a disabled global ingestion gate. The preflight is not wired into the ORA CLI; existing synthetic-only behavior is unchanged. External asset acquisition and use require explicit reviewed scope, immutable file provenance, raw and canonical SHA256 and verified redistribution/derivative rights. Do not pass a caller-controlled policy to a production authorization function. See `evidence/source_preflight_2026-12-07.json`.

## Offline source-format adapters

`python -m unittest -v test_source_adapters` exercises artificial Reactome six-column and GO GAF 2.2 fixtures. `source_adapters.py` records row accounting, canonical hashes, and GO mapping hashes. It retains exact human Ensembl gene IDs only; no implicit version stripping, gene symbol mapping or ontology ancestor propagation. Adapter output is NOT_AUTHORIZED and is rejected by the existing synthetic CLI. GO raw hash is for decompressed bytes; approved acquisition must separately track archive bytes. Reactome full-file memory is unmeasured. See evidence/asset_catalog_metadata_2026-12-07.json and evidence/source_adapter_validation_2026-12-07.json.

## Independent benchmark preparation

`benchmark_protocol.json` records metadata-only candidates, preliminary metrics and leakage controls. `python -m unittest -v test_benchmark_metrics` tests recovery ranking with ties, missing-target penalty, study-macro aggregation, null test completeness and exact split-ID overlap. No biological benchmark or eligible frozen sample holdout yet. Primary bulk RNA-seq and secondary single-cell/pseudobulk must remain separate. See evidence/benchmark_preparation_2026-12-07.json.

## Paired benchmark and bulk candidates

`benchmark_bulk_candidates.json` stores metadata-only TF knockdown candidates. GSE329070 and GSE292411 have explicit sample accessions, but are not approved holdout data. `python -m unittest -v test_paired_benchmark` verifies shared-universe paired study-macro MRR, cluster bootstrap, random baseline and null completeness. No scientific performance claim; small-study intervals are descriptive only. See evidence/paired_benchmark_validation_2026-12-07.json.

## Preferred lightweight knowledge candidate

Reactome v98 human GMT (300128 bytes on HTTP HEAD, version-addressed URL) is preferred over the full Ensembl mapping for the first acquisition review. No body downloaded; CANDIDATE and global DENY remain. WikiPathways 20260710 human GMT is a separately reviewed alternative (Entrez IDs, not directly compatible with the current exact-ID CLI). See `evidence/fixed_asset_preflight_2026-12-07.json`. Acquisition approval is distinct from analysis approval; HEAD metadata is not a checksum.

## Reactome GMT quarantine

`gmt_quarantine.py` is an offline bounded ZIP/GMT converter tested on artificial data only. It validates archive/member shape, CRC and size, counts duplicates, and emits raw, decompressed and canonical SHA256 lineage. It deliberately labels the gene namespace unverified and output NOT_AUTHORIZED; it is not a downloader or approved CLI input. Run `python -B -m unittest discover -v` for the integrated regression suite (49 tests at the recorded audit). See `evidence/gmt_quarantine_regression_2026-12-07.json`. The candidate-count regression in the previous policy test is corrected without relaxing global DENY.

## Synthetic ranked enrichment prototype

`rank_prototype.py` contains an offline numerical prototype of weighted preranked enrichment (exact small or seeded Monte Carlo gene-set null, sign-normalized NES, nominal p and BH over tested pathways) and descriptive signed-mean regulator baseline. `python -B -m unittest -v test_rank_prototype` validates eight synthetic tests, including an independent dense running-sum oracle. It rejects ties pending sensitivity review and is not connected to ingestion/CLI. BH is not Broad pooled NES FDR; no phenotype permutation, regulator significance or biological claim. OMA-05 preparation only; OMA-04 external gate remains DENY. See evidence/rank_prototype_validation_2026-12-07.json.

## Tie-block absolute ES prototype

`rank_block.py` is a separate offline prototype that evaluates running sums only at equal-statistic block boundaries and uses an unconditional absolute ES permutation p-value (exact small null or seeded Monte Carlo). It preserves ambiguous direction separately from absolute deviation. This statistic is not standard Broad GSEA and provides no NES; legacy `rank_prototype.py` remains unchanged. `python -B -m unittest -v test_rank_block` checks nine synthetic tests. See `evidence/rank_block_validation_2026-12-07.json`. No external ingestion authorization or biological performance claim.

## Signed competitive null prototype

`signed_null.py` implements fixed mapped sign-composition gene-label permutation, centered relative concordance, two-sided p-values and BH/BY corrections, with regulator/self and explicit contrast-target exclusions in both observed and null pools. It is an offline synthetic numerical prototype, not causal activity inference or a biological replicate null. `python -B -m unittest -v test_signed_null` checks nine tests. See `evidence/signed_null_validation_2026-12-07.json`.

## Integrated synthetic demonstration

Run `python synthetic_pipeline.py --scenario base --output demo_base` from this directory. Other built-in scenarios: `reversed`, `ties`. Outputs include JSON, method TSVs, original synthetic inputs and a manifest with parameters, module versions and checksums. The CLI accepts no caller data paths, refuses overwrite, and marks all results synthetic; legacy prerank is explicitly not tested for ties. `python -B -m unittest discover -v` passed 80 tests in the recorded audit. See `evidence/synthetic_pipeline_validation_2026-12-07.json` for actual CLI results and limitations. No external ingestion or deployment.

## Verified synthetic evidence bundles and networks

`evidence/demo_bundles/` contains the complete 29 output/input files from three reproduced synthetic runs plus three derived network JSON files. The bundle directories are verified against previously recorded manifest SHA256 via `bundle_verify.py`; `synthetic_network.py` builds a graph only from a pinned verified bundle. The network files sit outside the verified bundle directories. Synthetic input, regulator inference, signed prior and unevaluable/discordant edges are explicitly separated; no literature or causal claims. Concordance is descriptive and circular, not independent validation. See `evidence/bundle_network_validation_2026-12-07.json` for executed tests and exact artifact readback. OMA-06 preparation only.

## Offline evidence report

Open the saved `evidence/synthetic_report.html` locally, or run `python local_report.py --output synthetic_report.html` to generate it from the three pinned demo bundles. The report contains three signed SVG networks, regulator and pathway results, collapsible evidence tables, provenance and limitations. No scripts, external resources or upload controls; no overwrite or arbitrary input CLI. Five report tests and exact artifact readback passed. Browser visual/UX tests have not been performed; graph is static with native expandable details. OMA-10 preparation only; see `evidence/local_report_validation_2026-12-07.json`.

## Critical statistical limitation — correlated target null

The independent stress audit `python -B -m evidence.audit_correlated_null` (run from the product directory) uses a fixed all-positive 10-gene regulon in one of ten correlated gene blocks, no true mean effects, 300 replicates per rho, 399 random permutations per replicate. Nominal 5% rejection was 13/300 at rho=0, 102/300 at rho=.3, and 165/300 at rho=.7. **SCIENTIFIC CALIBRATION FAIL under the tested correlated global null.** Do not interpret prototype regulator p/q values as biological significance. BY does not correct invalid marginal p-values. A sample-level design-aware or validated correlation-aware method and independent comparison are required. Results and all 900 p-values: `evidence/correlated_null_audit_2026-12-07.json`. The offline report is still a labeled synthetic demonstration; local headless PNG generation passed, not visual QA. External ingestion DENY unchanged.

## Synthetic numerical stability correction

`exact_signed` delegates to the bounded exact represented-number calculation in `stable_prototypes.py`. The prior offset-dependent tolerance defect is preserved in `evidence/numerical_stability_audit_2026-12-07.json`; the corrected adapter, family BH/BY and zero-mass CLR sensitivity candidate pass 37 targeted tests, including 100 new unequal-block oracle cases. These are synthetic-only; the full 127-test regression passes on a fresh Windows checkout with scoped `.gitattributes` byte preservation. Independent R comparator and biological validation remain pending. External source DENY is unchanged.

## Windows reproducibility and benchmark preflight

The product-local `.gitattributes` preserves bytes of SHA256-pinned synthetic bundles and the stored HTML report. A clean Windows checkout with `core.autocrlf=true` at `e86c65708f6b64bbb95e13df80374cbdd0f312eb` preserved all 33 pinned files and passed 127/127 tests. The initial 3 report failures caused by LF-to-CRLF conversion are retained in the evidence. Benchmark metadata now identifies 20 sample accessions across three series and two study groups; GSE292415 has an unresolved treatment-label conflict. No external assets acquired or authorized; see `evidence/full_regression_and_benchmark_preflight_2026-12-07.json`.

## Integrated synthetic V1–V4 demo

From product root: `python -B integrated_demo.py --output <new-directory>`. Runs the existing mRNA DEG demo separately from the matched host/microbiome fixture, sample-level regulator analysis, microbiome QC, CLR PERMANOVA and fixed-reference DA, plus descriptive partial correlations. `report.html` links the previous pinned network demonstration with an explicit calibration-failure warning. `manifest.json` is written last and records input, output and implementation hashes. Verify with `integrated_demo.verify(path, trusted_manifest_sha256)`. Do not pass external input or reuse an existing output directory. Archived actual run: `evidence/integrated_demo/`; 163/163 regression tests and 14/14 output hashes verified. All scientific/business gates remain HOLD, external ingestion DENY. See `evidence/integrated_demo_validation_2026-12-07.json`.

## Offline network explorer

Run `python -B offline_explorer.py --output <new-directory>` to explore three pinned synthetic network scenarios using native HTML disclosure panels. It verifies the integrated report and graph digests before rendering. Archived demo: `evidence/offline_explorer/`. 167 regression tests pass; desktop report and isolated expanded graph QA view visibly rendered. 390px clipping and blank fragment captures remain unresolved; actual keyboard/pointer and accessibility conformance not certified. Legacy competitive calibration FAIL, scientific HOLD, external ingestion DENY. See `evidence/offline_explorer_validation_2026-12-07.json`.

## Benchmark lineage preflight (synthetic only)

`benchmark_lineage.py` checks declared canonical study, sample (including control specimen), run, biological unit, control pool and prior/training/selection overlap, rights and assignment completeness before independent split evaluation. It never authorizes acquisition or scientific validation. `null_bounds()` preserves missing outcomes in contrast and study-group any-positive descriptive bounds; these are different estimands, not calibration certification. Run `python -B -m unittest -v test_benchmark_lineage` from product root. The 16 isolated tests passed against the exact existing benchmark_metrics.py Git blob; no complete product regression or actual candidate identity verification was performed. See `evidence/benchmark_lineage_preflight_2026-12-07.json`. Integration with paired_benchmark and a verified canonical identity ledger remains pending.

## Frozen benchmark adapter (synthetic only)

`frozen_benchmark.freeze(spec)` validates a score-free lineage/holdout roster with fixed domain, universe, target orientation and methods. Retain its digest independently before scoring. `evaluate(spec, expected_sha256, outcomes)` calls existing paired metrics and null bounds, retains absent outcomes, rejects extra/duplicate cases and incomplete supplied null families. Fixed synthetic alpha .05, bootstrap seed 7303 and draws 10000. All scientific/acquisition flags remain false. Run `python -B -m unittest -v test_frozen_benchmark test_benchmark_lineage`. The 34 isolated tests passed against matching existing source Git blobs. See `evidence/frozen_benchmark_integration_2026-12-07.json`. No real-data rights, source/score provenance or independent prescore timestamp is authenticated; full regression remains pending. Existing direct metrics functions remain unchanged.

## Synthetic score provenance adapter

`score_provenance.prepare(config)` freezes a synthetic prior with edge identifiers, score method registry, exact gene universes and contrast direction together with the existing frozen benchmark roster. `run(config, expected_sha256, inputs)` calculates signed and unsigned target means using only mapped edges after excluding the perturbed gene globally and each regulator's self edge; direct expression is a separate baseline. The edge ledger preserves excluded, mapped and missing edges. Null q-values are not calculated and remain unknown. Run `python -B -m unittest -v test_score_provenance test_frozen_benchmark test_benchmark_lineage`. 52 isolated tests passed; full product regression and real evidence validation remain pending. See `evidence/score_provenance_integration_2026-12-07.json`. Exact identifiers are not verified biological aliases; no acquisition or scientific authorization.

## Sample-level synthetic score bridge

`sample_score_bridge.pin(config, metadata)` freezes the prior/benchmark configuration and bulk sample metadata; sample, biological unit and control specimen IDs must match declared lineage. `run()` checks matrix row/column IDs and calls the unchanged `stable_prototypes.exact_family()` on signed, unsigned and direct-expression targets. The perturbation gene and regulator self edge are excluded from regulon methods. BY q-values are submitted to frozen null evaluation only for a complete family; partial families remain unknown. This is a synthetic equal-weight stratum contrast, not a DE engine or biological validation. Run `python -B -m unittest -v test_sample_score_bridge test_score_provenance test_frozen_benchmark test_benchmark_lineage`. 68 isolated tests passed, not a complete product regression. See `evidence/sample_score_bridge_validation_2026-12-07.json`.

## Covariate-adjusted synthetic benchmark

`covariate_score_bridge.pin(config, metadata, covariates)` binds the existing sample gate to one declared fixed pre-treatment covariate per case. `run()` uses exact represented rational residualized score means with complete-randomization assignment enumeration (6–16 samples); this is not an ANCOVA coefficient. Paired/blocked and observational designs are unsupported. Fully explained scores are unscored; incomplete null families remain unknown. Run `python -B -m unittest -v test_covariate_score_bridge test_sample_score_bridge test_score_provenance test_frozen_benchmark test_benchmark_lineage`. 82 isolated tests and 60 independent effect/extreme/p comparisons passed. Run the audit script only in a scratch copy, because it writes JSON outputs to the working directory. See `evidence/covariate_score_bridge_validation_2026-12-07.json`. No biological inference or external acquisition authorized.

## Combined subset regression and exact assignment audit

A single-process test run of 29 verified existing Python files (root and validation supplement suites) passed 191/191 tests, including 50 existing core tests, 82 benchmark tests and 59 supplement tests. This is a partial checkout, not the complete product regression. `audit_fixed_assignment.py` exhausts 252 assignments of one fixed synthetic sharp-null matrix and compares 4,536 BY q-values from the actual unadjusted and adjusted bridge functions to statsmodels 0.14.6. All comparisons matched within 1e-12. Run the audit only in an isolated scratch copy; it writes `fixed_assignment_audit.json`. This does not establish real-data calibration. See `evidence/combined_regression_and_assignment_audit_2026-12-07.json`.

## Real public-data workflow (expression-table tier)

`real_data/` runs the pipeline on three published bulk RNA-seq studies (Blanco-Melo 2020 Cell, Arunachalam 2020 Science, Riaz 2017 Cell; 9 contrasts): PyDESeq2 DE, unchanged `engine.ora` on Reactome 98, Hallmark/Reactome preranked GSEA, CollecTRI TF and PROGENy pathway footprints, nine figures and a self-contained HTML report. 11/11 literature checks pass. These checks were written after the first run, so they are not a held-out validation. Inputs are pinned by SHA256 and are not committed. Customer input has two tiers, raw FASTQ and expression table, priced differently. Only the expression-table tier is implemented. Research use only; see `real_data/README.md` and `evidence/real_data_run_2026-12-08/` (OMA-12).
