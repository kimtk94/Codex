"""Dataset loaders for the expression-table tier (public GEO count tables).

Each loader returns (counts: genes x samples DataFrame of non-negative integers,
metadata: samples DataFrame, id_namespace). Raw files are never committed;
their SHA256 must match the pinned values below before loading.
"""
import gzip
import hashlib
import io
from pathlib import Path

import pandas as pd

PINNED = {
    "GSE147507/GSE147507_RawReadCounts_Human.tsv.gz": "9a5db6347ee8737c6a2b9dc00a093cd4ed64b20a606e676b380673200de444a5",
    "GSE147507/GSE147507-GPL18573_series_matrix.txt.gz": "5c5bcad757327bcac427058267e3a8c31d59a628ed09847576f49809d177d4b9",
    "GSE152418/GSE152418_p20047_Study1_RawCounts.txt.gz": "7ef898d66607fa1e911370549dcb229a90d99857584018ab62b7bb8c3560481b",
    "GSE152418/GSE152418_series_matrix.txt.gz": "0475ae4be8f56997d1fc475f7aaa1306cd256e49bf63d5234a64a6c992529c0c",
    "GSE91061/GSE91061_BMS038109Sample.hg19KnownGene.raw.csv.gz": "11f69d1cee7771304732c88a5bfa79fdb4fc364d840e75e77e3baa833d08a07a",
    "GSE91061/GSE91061_series_matrix.txt.gz": "f3ebd04d019afab9f12af0b92cfcafa516bb2b170f5b45d22d5e330e2eebdca0",
}

CITATIONS = {
    "GSE147507": "Blanco-Melo D et al. Imbalanced host response to SARS-CoV-2 drives development of COVID-19. Cell 2020;181:1036-1045. PMID 32416070",
    "GSE152418": "Arunachalam PS et al. Systems biological assessment of immunity to mild versus severe COVID-19 infection in humans. Science 2020;369:1210-1220. PMID 32788292",
    "GSE91061": "Riaz N et al. Tumor and microenvironment evolution during immunotherapy with nivolumab. Cell 2017;171:934-949. PMID 29033130",
}


def verified_bytes(root, rel):
    raw = (Path(root) / rel).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != PINNED[rel]:
        raise ValueError(f"checksum mismatch for {rel}: {digest}")
    return raw


def series_matrix(root, rel):
    """Parse !Sample_ rows of a GEO series matrix into a samples DataFrame."""
    text = gzip.decompress(verified_bytes(root, rel)).decode("utf-8")
    fields = {}
    for line in text.splitlines():
        if not line.startswith("!Sample_"):
            continue
        key, *vals = line.split("\t")
        vals = [v.strip('"') for v in vals]
        key = key[len("!Sample_"):]
        if key == "characteristics_ch1":
            for v in vals:
                if ": " in v:
                    k = v.split(": ", 1)[0]
                    fields.setdefault("ch:" + k, [None] * len(vals))
            for i, v in enumerate(vals):
                if ": " in v:
                    k, x = v.split(": ", 1)
                    fields["ch:" + k][i] = x
        elif key not in fields:
            fields[key] = vals
    return pd.DataFrame(fields)


def _int_counts(df):
    if df.isna().any().any() or (df < 0).any().any():
        raise ValueError("counts must be complete and non-negative")
    rounded = df.round()
    if not (rounded == df).all().all():
        raise ValueError("counts must be integers")
    return rounded.astype("int64")


def load_gse147507(root):
    counts = pd.read_csv(io.BytesIO(gzip.decompress(verified_bytes(root, "GSE147507/GSE147507_RawReadCounts_Human.tsv.gz"))), sep="\t", index_col=0)
    meta = series_matrix(root, "GSE147507/GSE147507-GPL18573_series_matrix.txt.gz").set_index("title")
    meta = meta.loc[counts.columns]
    parts = counts.columns.str.extract(r"^(Series\d+)_(.+?)_(.+)_(\d+)$")
    parts.index = counts.columns
    meta["series"], meta["cell"], meta["condition"], meta["replicate"] = parts[0], parts[1], parts[2], parts[3]
    return _int_counts(counts), meta, "HGNC_symbol"


def load_gse152418(root):
    counts = pd.read_csv(io.BytesIO(gzip.decompress(verified_bytes(root, "GSE152418/GSE152418_p20047_Study1_RawCounts.txt.gz"))), sep="\t", index_col=0)
    meta = series_matrix(root, "GSE152418/GSE152418_series_matrix.txt.gz").set_index("title")
    meta = meta.loc[counts.columns]
    meta["severity"] = meta["ch:severity"]
    meta["sex"] = meta["ch:gender"]
    meta["condition"] = meta["severity"].map(lambda s: "Healthy" if s == "Healthy" else ("Convalescent" if s == "Convalescent" else "COVID19"))
    return _int_counts(counts), meta, "Ensembl_gene"


def load_gse91061(root):
    counts = pd.read_csv(io.BytesIO(gzip.decompress(verified_bytes(root, "GSE91061/GSE91061_BMS038109Sample.hg19KnownGene.raw.csv.gz"))), index_col=0)
    counts.index = counts.index.astype(str)
    meta = series_matrix(root, "GSE91061/GSE91061_series_matrix.txt.gz").set_index("title")
    meta = meta.loc[counts.columns]
    meta["patient"] = meta.index.str.split("_").str[0]
    meta["visit"] = meta["ch:visit (pre or on treatment)"]
    meta["response"] = meta["ch:response"]
    return _int_counts(counts), meta, "Entrez_gene"


LOADERS = {"GSE147507": load_gse147507, "GSE152418": load_gse152418, "GSE91061": load_gse91061}
