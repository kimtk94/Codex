# OmicsMechanism — research-use interpretation platform (working title)

Status: bootstrap specification only. No validated analytical engine, production deployment, or commercial license clearance yet.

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
