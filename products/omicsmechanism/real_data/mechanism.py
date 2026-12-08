"""Mechanism layer on real DE tables: engine ORA, preranked GSEA, TF and pathway activity.

Knowledge sources (pinned by SHA256 in refs_manifest.json):
- Reactome release 98 GMT (CC0) - ORA via engine.ora and preranked GSEA
- MSigDB Hallmark v2026.2.Hs (CC BY 4.0, attribution) - preranked GSEA, sample scores
- CollecTRI via OmniPath (license=academic) - TF activity, RESEARCH USE ONLY until commercial review
- PROGENy via OmniPath - pathway activity, RESEARCH USE ONLY until commercial review
TF/pathway activities are footprint-based inferences, not observed activity or causal proof.
"""
import hashlib
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import engine  # noqa: E402

REFS = json.loads((HERE / "refs_manifest.json").read_text())


def _checked(root, name):
    raw = (Path(root) / name).read_bytes()
    want = REFS["files"][name]["sha256"]
    got = hashlib.sha256(raw).hexdigest()
    if got != want:
        raise ValueError(f"reference checksum mismatch: {name}")
    return raw


def read_gmt_bytes(raw, human_only=False):
    sets = {}
    for line in raw.decode("utf-8").splitlines():
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3:
            continue
        name, desc, genes = parts[0], parts[1], [g for g in parts[2:] if g]
        if human_only and not desc.startswith("R-HSA-"):
            continue
        key = f"{desc} {name}" if human_only else name
        sets[key] = sorted(set(genes))
    return sets


def load_reactome(root):
    z = zipfile.ZipFile(io.BytesIO(_checked(root, "ReactomePathways.gmt.zip")))
    return read_gmt_bytes(z.read("ReactomePathways.gmt"), human_only=True)


def load_hallmark(root):
    return read_gmt_bytes(_checked(root, REFS["hallmark_file"]))


def load_collectri(root, approved):
    c = pd.read_csv(io.BytesIO(_checked(root, "collectri_omnipath.tsv")), sep="\t",
                    usecols=["source_genesymbol", "target_genesymbol", "consensus_stimulation", "consensus_inhibition"])
    c = c[c["source_genesymbol"].isin(approved) & c["target_genesymbol"].isin(approved)]
    c["weight"] = np.where(c["consensus_inhibition"] & ~c["consensus_stimulation"], -1.0, 1.0)
    c = c.drop_duplicates(["source_genesymbol", "target_genesymbol"])
    return c.rename(columns={"source_genesymbol": "source", "target_genesymbol": "target"})[["source", "target", "weight"]]


def load_progeny(root, approved, top=500):
    p = pd.read_csv(io.BytesIO(_checked(root, "progeny_omnipath.tsv")), sep="\t")
    p = p[p["genesymbol"].isin(approved)]
    w = p.pivot_table(index=["record_id", "genesymbol"], columns="label", values="value", aggfunc="first").reset_index()
    w["weight"] = w["weight"].astype(float)
    w["p_value"] = w["p_value"].astype(float)
    w = w.sort_values("p_value").groupby("pathway").head(top)
    w = w.drop_duplicates(["pathway", "genesymbol"])
    return w.rename(columns={"pathway": "source", "genesymbol": "target"})[["source", "target", "weight"]]


def ulm(stat, net, min_n=5):
    """Univariate linear model (decoupleR-style ULM): stat ~ a + b*weight over the tested universe."""
    y = stat.astype(float)
    genes = y.index
    rows = []
    for src, g in net.groupby("source"):
        g = g[g["target"].isin(genes)]
        if len(g) < min_n:
            continue
        x = pd.Series(0.0, index=genes)
        x[g["target"].to_numpy()] = g["weight"].to_numpy()
        res = stats.linregress(x.to_numpy(), y.to_numpy())
        t = res.slope / res.stderr if res.stderr > 0 else 0.0
        p = 2 * stats.t.sf(abs(t), len(y) - 2)
        rows.append(dict(source=src, n_targets=len(g), score=t, pvalue=p))
    out = pd.DataFrame(rows)
    out["padj"] = stats.false_discovery_control(out["pvalue"].to_numpy(), method="bh")
    return out.sort_values("pvalue").reset_index(drop=True)


def engine_ora(de, sets, alpha=0.05, min_abs_fc=1.0):
    """Validate the DE table through engine.load_genes and run engine.ora unchanged."""
    buf = io.StringIO()
    de[list(engine.FIELDS)].to_csv(buf, sep="\t", index=False, float_format="%.17g")
    meta = dict(species="Homo sapiens", id_namespace="HGNC_symbol", numerator="numerator", denominator="denominator",
                contrast_definition="numerator_minus_denominator", complete_tested_universe=True,
                statistic_type="wald_z", tested_gene_ids=list(de["gene_id"]))
    genes = engine.load_genes(buf.getvalue().encode("utf-8"), meta)
    rows = engine.ora(genes, {k: set(v) for k, v in sets.items()}, alpha=alpha, min_abs_fc=min_abs_fc)
    df = pd.DataFrame(rows)
    df["hit_ids"] = df["hit_ids"].map(lambda x: ";".join(x))
    return df


def prerank(de, sets, seed=7, permutations=1000, min_size=15, max_size=500):
    import gseapy
    rnk = de.set_index("gene_id")["statistic"].sort_values(ascending=False)
    pre = gseapy.prerank(rnk=rnk, gene_sets=sets, min_size=min_size, max_size=max_size,
                         permutation_num=permutations, seed=seed, threads=4, outdir=None, verbose=False)
    r = pre.res2d.copy()
    r = r.rename(columns={"Term": "pathway", "NES": "nes", "NOM p-val": "pvalue", "FDR q-val": "fdr", "Lead_genes": "lead_genes"})
    for col in ("nes", "pvalue", "fdr"):
        r[col] = r[col].astype(float)
    return r[["pathway", "nes", "pvalue", "fdr", "lead_genes"]].sort_values("pvalue").reset_index(drop=True)


def sample_scores(lognorm, sets, min_n=10):
    """Per-sample module score: mean of gene-wise z-scores (within the contrast's samples)."""
    z = lognorm.sub(lognorm.mean(axis=1), axis=0).div(lognorm.std(axis=1).replace(0, np.nan), axis=0).dropna()
    out = {}
    for name, genes in sets.items():
        g = z.index.intersection(genes)
        if len(g) >= min_n:
            out[name] = z.loc[g].mean()
    return pd.DataFrame(out).T
