"""Raw-data tier: FASTQ -> fastp -> salmon -> gene counts, plus a check against the authors' count table.

Designed to run on Google Colab or any Linux machine with salmon and fastp on PATH
(see colab_raw_tier.ipynb). The expression-table tier then takes the gene counts unchanged.

Gene counts are salmon NumReads summed over transcripts of a gene and over technical runs
(lanes) of a sample, then rounded. This is the simple-sum approach (as tximport
countsFromAbundance="no"), which is valid for DESeq2 with default size factors.
"""
import argparse
import gzip
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats


def runs_by_sample(ena_tsv, sample_regex):
    t = pd.read_csv(ena_tsv, sep="\t", dtype=str).drop_duplicates("run_accession")
    t = t[t["sample_title"].str.match(sample_regex)]
    if t.empty:
        raise ValueError("no runs match the sample filter")
    return {s: sorted(g["run_accession"]) for s, g in t.groupby("sample_title")}, t


def tx2gene_from_gencode(fasta_gz):
    """GENCODE transcript headers: >ENST|ENSG|OTTHUMG|OTTHUMT|TX_NAME|GENE_NAME|len|biotype|"""
    m = {}
    with gzip.open(fasta_gz, "rt") as fh:
        for line in fh:
            if line.startswith(">"):
                f = line[1:].strip().split("|")
                m[f[0]] = (f[1], f[5])
    return m


def gene_counts(quant_files_by_sample, tx2gene, id_type="symbol"):
    """Sum NumReads per gene across transcripts and across runs; return integer gene x sample table."""
    cols = {}
    unmapped = 0
    for sample, files in quant_files_by_sample.items():
        total = None
        for f in files:
            q = pd.read_csv(f, sep="\t", usecols=["Name", "NumReads"])
            total = q.set_index("Name")["NumReads"] if total is None else total.add(q.set_index("Name")["NumReads"], fill_value=0)
        genes = total.index.map(lambda tx: tx2gene.get(tx.split("|")[0], (None, None))[1 if id_type == "symbol" else 0])
        unmapped += int(pd.isna(genes).sum())
        cols[sample] = total.groupby(genes).sum()
    counts = pd.DataFrame(cols).fillna(0).round().astype("int64")
    return counts, unmapped


def compare_to_reference(raw_counts, ref_counts, min_count=10):
    """Per-sample agreement between raw-tier counts and the authors' published counts."""
    genes = raw_counts.index.intersection(ref_counts.index)
    rows = []
    for s in raw_counts.columns.intersection(ref_counts.columns):
        a, b = raw_counts.loc[genes, s], ref_counts.loc[genes, s]
        keep = (a >= min_count) | (b >= min_count)
        la, lb = np.log2(a[keep] + 1), np.log2(b[keep] + 1)
        rows.append(dict(sample=s, genes_compared=int(keep.sum()),
                         spearman=float(stats.spearmanr(a[keep], b[keep]).statistic),
                         pearson_log2=float(np.corrcoef(la, lb)[0, 1]),
                         within_2fold=float((np.abs(la - lb) <= 1).mean()),
                         library_ratio=float(a.sum() / b.sum())))
    return pd.DataFrame(rows), int(len(genes))


def sh(cmd, log):
    with open(log, "a") as fh:
        fh.write("$ " + " ".join(map(str, cmd)) + "\n")
        fh.flush()
        subprocess.run(list(map(str, cmd)), check=True, stdout=fh, stderr=subprocess.STDOUT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ena", required=True, help="ENA filereport TSV (run_accession, sample_title, fastq_ftp, fastq_bytes)")
    ap.add_argument("--samples", default=r"^Series1_NHBE_", help="regex on sample_title")
    ap.add_argument("--index", required=True, help="salmon index directory")
    ap.add_argument("--transcripts", required=True, help="GENCODE transcripts .fa.gz used for the index")
    ap.add_argument("--work", required=True)
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--reference-counts", help="authors' count table to compare against (optional)")
    ap.add_argument("--keep-fastq", action="store_true")
    a = ap.parse_args()
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    log = work / "commands.log"
    groups, table = runs_by_sample(a.ena, a.samples)
    url = dict(zip(table["run_accession"], table["fastq_ftp"]))
    quant = {}
    for sample, runs in groups.items():
        quant[sample] = []
        for r in runs:
            qdir = work / "salmon" / r
            if not (qdir / "quant.sf").exists():
                fq = work / f"{r}.fastq.gz"
                trimmed = work / f"{r}.trim.fastq.gz"
                if not fq.exists():
                    sh(["curl", "-sSfL", "--retry", "3", "-o", fq, "https://" + url[r]], log)
                sh(["fastp", "-i", fq, "-o", trimmed, "-w", a.threads, "-j", work / f"{r}.fastp.json", "-h", work / f"{r}.fastp.html"], log)
                sh(["salmon", "quant", "-i", a.index, "-l", "A", "-r", trimmed, "-p", a.threads, "--validateMappings", "-o", qdir], log)
                if not a.keep_fastq:
                    fq.unlink(missing_ok=True)
                    trimmed.unlink(missing_ok=True)
            quant[sample].append(qdir / "quant.sf")
    tx2gene = tx2gene_from_gencode(a.transcripts)
    counts, unmapped = gene_counts(quant, tx2gene)
    counts.to_csv(work / "raw_tier_gene_counts.tsv", sep="\t")
    qc = {}
    for sample, runs in groups.items():
        for r in runs:
            meta = json.loads((work / "salmon" / r / "aux_info" / "meta_info.json").read_text())
            fp = json.loads((work / f"{r}.fastp.json").read_text())
            qc[r] = dict(sample=sample, reads_in=fp["summary"]["before_filtering"]["total_reads"],
                         reads_after_fastp=fp["summary"]["after_filtering"]["total_reads"],
                         percent_mapped=meta["percent_mapped"], salmon_version=meta["salmon_version"])
    pd.DataFrame(qc).T.to_csv(work / "raw_tier_qc.tsv", sep="\t")
    summary = dict(samples=len(groups), runs=sum(map(len, groups.values())), genes=int(len(counts)), unmapped_transcripts=unmapped)
    if a.reference_counts:
        ref = pd.read_csv(a.reference_counts, sep="\t", index_col=0)
        cmp, shared = compare_to_reference(counts, ref)
        cmp.to_csv(work / "raw_vs_reference.tsv", sep="\t", index=False)
        summary.update(shared_genes=shared, median_spearman=float(cmp["spearman"].median()),
                       min_spearman=float(cmp["spearman"].min()))
    (work / "raw_tier_summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
