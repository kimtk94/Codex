"""Map DE tables to approved HGNC symbols with explicit loss accounting (HGNC data: CC0)."""
import pandas as pd


def load_hgnc(path):
    h = pd.read_csv(path, sep="\t", dtype=str, low_memory=False)
    return h[h["status"] == "Approved"]


def mapper(hgnc, namespace):
    if namespace == "Ensembl_gene":
        return dict(zip(hgnc["ensembl_gene_id"].dropna(), hgnc.loc[hgnc["ensembl_gene_id"].notna(), "symbol"]))
    if namespace == "Entrez_gene":
        return dict(zip(hgnc["entrez_id"].dropna(), hgnc.loc[hgnc["entrez_id"].notna(), "symbol"]))
    if namespace == "HGNC_symbol":
        approved = set(hgnc["symbol"])
        m = {s: s for s in approved}
        # previous symbols only when they resolve to exactly one approved symbol and are not themselves approved
        prev = {}
        for sym, prevs in zip(hgnc["symbol"], hgnc["prev_symbol"].fillna("")):
            for p in filter(None, prevs.split("|")):
                prev.setdefault(p, set()).add(sym)
        for p, syms in prev.items():
            if p not in approved and len(syms) == 1:
                m[p] = next(iter(syms))
        return m
    raise ValueError("unsupported namespace")


def to_symbols(de, hgnc, namespace):
    m = mapper(hgnc, namespace)
    d = de.copy()
    d["source_id"] = d["gene_id"]
    d["gene_id"] = d["source_id"].map(m)
    unmapped = int(d["gene_id"].isna().sum())
    d = d.dropna(subset=["gene_id"])
    d = d.sort_values("baseMean", ascending=False)
    dup = int(d.duplicated("gene_id").sum())
    d = d.drop_duplicates("gene_id", keep="first")
    return d.reset_index(drop=True), dict(input=int(len(de)), unmapped=unmapped,
                                         collapsed_duplicates=dup, output=int(len(d)))
