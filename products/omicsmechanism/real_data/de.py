"""Expression-table tier: count matrix + sample metadata -> validated DE table.

Uses PyDESeq2 (Wald test, unshrunk log2FC) so the output satisfies the
engine.load_genes contract (signed wald_z statistic, sign agreement).
"""
import math

import numpy as np
import pandas as pd
from pydeseq2.dds import DeseqDataSet
from pydeseq2.ds import DeseqStats
from pydeseq2.default_inference import DefaultInference


def select(counts, meta, spec):
    keep = pd.Series(True, index=meta.index)
    for col, allowed in spec.get("filter", {}).items():
        keep &= meta[col].isin(allowed)
    m = meta[keep].copy()
    if spec.get("paired"):
        # one sample per patient and visit; duplicated libraries are dropped deterministically
        m = m[~m.duplicated(["patient", spec["factor"]], keep="first")]
        both = m.groupby("patient")[spec["factor"]].nunique()
        m = m[m["patient"].isin(both[both == 2].index)]
    c = counts[m.index]
    return c, m


def run_deseq(counts, meta, spec, min_count=10, seed=0):
    c, m = select(counts, meta, spec)
    factor = spec["factor"]
    groups = m[factor].value_counts()
    if set(groups.index) != {spec["numerator"], spec["denominator"]} or groups.min() < 2:
        raise ValueError(f"{spec['id']}: need >=2 samples per group, got {groups.to_dict()}")
    # pre-filter: at least min_count reads in at least the smaller group size of samples
    keep = (c >= min_count).sum(axis=1) >= groups.min()
    c = c[keep]
    design_cols = list(spec.get("covariates", [])) + [factor]
    md = m[design_cols].astype(str).copy()
    # pydeseq2 forbids underscores in factor levels for contrasts; map to safe labels
    level = {spec["numerator"]: "num", spec["denominator"]: "den"}
    md[factor] = md[factor].map(level)
    for cov in spec.get("covariates", []):
        md[cov] = md[cov].str.replace("_", "-")
    formula = "~ " + " + ".join(design_cols)
    np.random.seed(seed)
    dds = DeseqDataSet(counts=c.T, metadata=md, design=formula, refit_cooks=True,
                       inference=DefaultInference(n_cpus=4), quiet=True)
    dds.deseq2()
    st = DeseqStats(dds, contrast=[factor, "num", "den"], inference=DefaultInference(n_cpus=4), quiet=True)
    st.summary()
    res = st.results_df.copy()
    res = res[np.isfinite(res["stat"]) & np.isfinite(res["pvalue"]) & np.isfinite(res["log2FoldChange"])]
    res["padj"] = bh(res["pvalue"].to_numpy())
    out = pd.DataFrame({"gene_id": res.index, "log2fc": res["log2FoldChange"].to_numpy(),
                        "statistic": res["stat"].to_numpy(), "pvalue": res["pvalue"].to_numpy(),
                        "padj": res["padj"].to_numpy(), "baseMean": res["baseMean"].to_numpy()})
    # engine contract: identical sign of effect and statistic, including zero
    zero = (np.sign(out["log2fc"]) != np.sign(out["statistic"]))
    out = out[~zero]
    vst = np.log2(dds.layers["normed_counts"] + 1)
    norm = pd.DataFrame(vst, index=c.columns, columns=c.index).T
    info = dict(n_samples=int(len(m)), groups={str(k): int(v) for k, v in groups.items()},
                design=formula, genes_tested=int(len(out)), genes_filtered=int((~keep).sum()),
                sign_mismatch_dropped=int(zero.sum()), samples=list(map(str, m.index)))
    return out.reset_index(drop=True), norm, m, info


def bh(p):
    p = np.asarray(p, float)
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    adj = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(adj, 1.0)
    return out
