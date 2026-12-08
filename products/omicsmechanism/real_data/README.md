# Real public-data workflow (research use only)

This folder runs the OmicsMechanism pipeline on published bulk RNA-seq data instead of synthetic fixtures.
It was added at the owner's request on 2026-12-08 for research-use validation. The existing synthetic CLI,
`source_policy.json` and its global DENY gate are unchanged. This folder pins its own reference files by
SHA256 in `refs_manifest.json`; commercial use still needs the OMA-04 license review.

## Two input tiers

The product takes two kinds of customer input, and they are priced differently.

| Tier | Customer provides | Pipeline steps | Status |
|---|---|---|---|
| Raw data | FASTQ (+ sample sheet) | QC/trimming (fastp) → quantification (salmon against a pinned GENCODE transcriptome) → gene-level counts (tximport-style summary) → expression-table tier | Designed, **not implemented or run** |
| Expression table | Gene × sample raw count matrix + sample metadata, or a complete DE table | Checksum and schema check → DE (PyDESeq2) → ID mapping (HGNC) → mechanism layer → figures → report | Implemented and run on 3 studies |

The raw tier adds compute, storage and QC work, and ends by producing exactly the count matrix that the
expression-table tier takes. Raw-tier validation needs SRA access and a pinned transcriptome; this
analysis environment cannot reach NCBI, so it must run on a machine that can.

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
