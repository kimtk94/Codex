# Real public-data workflow (research use only)

This folder runs the OmicsMechanism pipeline on published bulk RNA-seq data instead of synthetic fixtures.
It was added at the owner's request on 2026-12-08 for research-use validation. The existing synthetic CLI,
`source_policy.json` and its global DENY gate are unchanged. This folder pins its own reference files by
SHA256 in `refs_manifest.json`; commercial use still needs the OMA-04 license review.

## Two input tiers

The product takes two kinds of customer input, and they are priced differently.

| Tier | Customer provides | Pipeline steps | Status |
|---|---|---|---|
| Raw data | FASTQ (+ sample sheet) | QC/trimming (fastp) → quantification (salmon, pinned GENCODE v47) → gene counts (NumReads summed over transcripts and lanes) → expression-table tier | Implemented (`raw_tier.py`, `colab_raw_tier.ipynb`) and unit-tested; **on hold (owner decision 2026-12-09), not executed on real FASTQ** |
| Expression table (counts) | Gene × sample raw count matrix + sample metadata | Checksum and schema check → DE (PyDESeq2) → ID mapping (HGNC) → mechanism layer → cell-population scores → figures → report | Implemented and run on 3 studies |
| Expression table (DE only) | Complete DE table (all tested genes) + JSON metadata | Validation (rejects filtered DEG lists, sign mismatches, non-human) → mechanism layer → summary figure (`de_table_tier.py`) | Implemented; tested on a re-exported real DE table (identical ORA result) |

The raw tier adds compute, storage and QC work, and ends by producing exactly the count matrix that the
expression-table tier takes. It runs on Google Colab without admin rights (`colab_raw_tier.ipynb`):
GSE147507 Series1 NHBE (24 runs, about 9 GB) is quantified and compared with the authors' counts,
both per sample and through the same DE contrast.

## Customer entry point (expression-table tier)

`customer_run.py` takes a customer's count table, sample table and `project.json` (templates and a Korean
guide in `templates/`), validates them (raw integer counts, sample matching, group sizes, species, gene ID
type detected automatically), and writes DE and mechanism tables, figures and a self-contained report.
Run on GSE152418 and GSE91061 re-exported in customer format, it reproduced the study runs exactly
(identical Wald statistics and DEG counts), and it rejected a scaled (non-integer) table.

## Studies and contrasts

| GEO | Paper | Contrasts |
|---|---|---|
| GSE147507 | Blanco-Melo et al., Cell 2020 | SARS-CoV-2 vs mock in NHBE, Calu-3, A549-ACE2; ruxolitinib + SARS-CoV-2 vs SARS-CoV-2; IFN-β 6 h vs mock (positive control) |
| GSE152418 | Arunachalam et al., Science 2020 | PBMC COVID-19 vs healthy (~ sex + condition) |
| GSE91061 | Riaz et al., Cell 2017 | Melanoma on vs pre nivolumab, paired by patient, for PR/CR and PD separately; pre-treatment PR/CR vs PD |

All contrasts are declared in `contrasts.json` before analysis. Mock samples are matched within their
experimental series.

## Mechanism layer

- `engine.ora`, unchanged, on Reactome 98 (CC0). Each DE table passes `engine.load_genes` first.
- Preranked GSEA (gseapy, seed 7, 1000 permutations) on the Wald statistic, using Hallmark v2026.2 (CC BY 4.0) and Reactome.
- TF activity: ULM on CollecTRI (OmniPath, academic subset, ±1 weights).
- Pathway activity: ULM on PROGENy (top 500 genes per pathway).
- Cell-population scores: MCP-counter markers (GPL-3), mean log2 expression per population (`deconvolution.py`, Fig10). Relative within a dataset, not fractions.

## Run

```bash
pip install -r real_data/requirements.txt
python -B real_data/run_all.py --data <GEO folder> --refs <reference folder> --output <new folder>
python -B -m unittest real_data.test_real_data      # synthetic unit tests, no data needed
```

Raw GEO files and reference files are not committed. `datasets.py` and `refs_manifest.json` pin their
SHA256 values, and loading fails on a mismatch. A full run takes about 7 minutes on 4 CPUs, and a second
run gave byte-identical DE and mechanism tables.

## Results (evidence/real_data_run_2026-12-08/)

- 11/11 literature checks pass (`known_answers.json`). These checks were written after the first run,
  so they show that the workflow reproduces published findings, not a held-out validation.
- Nine figures with captions are in `figures/`.

## Limitations

- TF and pathway scores are footprint inferences, not observed activity or causal evidence.
- ULM t-values and gseapy gene-set permutation ignore inter-gene correlation and are anti-conservative.
  For example, non-responder melanoma has 0 DEGs but many starred gene sets. This is the same issue as
  the project's correlated-null audit (OMA-05). Read stars as a ranking.
- Melanoma biopsies mix tumor and immune cells, so on-treatment changes partly reflect tumor content.
- Two melanoma libraries share patient Pt109 On; the first is kept in paired analyses.
