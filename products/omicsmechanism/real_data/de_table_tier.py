"""DE-table tier: a customer-supplied complete DE table -> validated -> mechanism layer -> figures.

Input: TSV with columns gene_id, log2fc, statistic, pvalue, padj (+ optional baseMean)
and a JSON metadata file:
  {"species": "Homo sapiens", "id_namespace": "HGNC_symbol"|"Ensembl_gene"|"Entrez_gene",
   "statistic_type": "wald_z"|"t"|"z", "numerator": "...", "denominator": "...",
   "complete_tested_universe": true, "contrast_label": "..."}
A significant-only DEG list is rejected: GSEA and TF activity need the full ranked universe.
"""
import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import idmap, mechanism  # noqa: E402

REQUIRED = ["gene_id", "log2fc", "statistic", "pvalue", "padj"]
MIN_GENES = 5000


def validate(de, meta):
    errors = []
    if meta.get("species") != "Homo sapiens":
        errors.append("only Homo sapiens is supported")
    if meta.get("statistic_type") not in {"wald_z", "t", "z"}:
        errors.append("statistic_type must be wald_z, t or z")
    if meta.get("complete_tested_universe") is not True:
        errors.append("complete_tested_universe must be true (a significant-only DEG list is not accepted)")
    if meta.get("numerator") in (None, "") or meta.get("numerator") == meta.get("denominator"):
        errors.append("numerator and denominator must be given and differ")
    missing = [c for c in REQUIRED if c not in de.columns]
    if missing:
        errors.append(f"missing columns: {missing}")
        return errors, de
    de = de.copy()
    for c in REQUIRED[1:]:
        de[c] = pd.to_numeric(de[c], errors="coerce")
    bad = ~np.isfinite(de[REQUIRED[1:]]).all(axis=1)
    if bad.any():
        errors.append(f"{int(bad.sum())} rows with missing or non-finite numbers")
    if de["gene_id"].duplicated().any():
        errors.append(f"{int(de['gene_id'].duplicated().sum())} duplicated gene IDs")
    if ((de["pvalue"] < 0) | (de["pvalue"] > 1) | (de["padj"] < 0) | (de["padj"] > 1)).any():
        errors.append("p-values outside [0, 1]")
    mism = (np.sign(de["log2fc"]) != np.sign(de["statistic"])) & ~bad
    if mism.any():
        errors.append(f"{int(mism.sum())} rows where log2fc and statistic signs disagree (shrunken effects need the unshrunk table)")
    if len(de) < MIN_GENES:
        errors.append(f"only {len(de)} genes; a complete tested universe is expected (>= {MIN_GENES})")
    if (de["padj"] < 0.05).mean() > 0.9:
        errors.append("over 90% of genes have padj<0.05; this looks like a filtered DEG list")
    return errors, de


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--de", required=True)
    ap.add_argument("--metadata", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--permutations", type=int, default=1000)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    meta = json.loads(Path(a.metadata).read_text())
    raw = pd.read_csv(a.de, sep="\t", dtype={"gene_id": str})
    errors, de = validate(raw, meta)
    report = dict(input_rows=int(len(raw)), errors=errors)
    if errors:
        (out / "validation.json").write_text(json.dumps(report, indent=1))
        print("REJECTED:\n- " + "\n- ".join(errors))
        sys.exit(2)
    if "baseMean" not in de.columns:
        de["baseMean"] = 0.0
    hgnc = idmap.load_hgnc(Path(a.refs) / "hgnc_complete_set.txt")
    sym, mapinfo = idmap.to_symbols(de, hgnc, meta["id_namespace"])
    report["mapping"] = mapinfo
    sym.to_csv(out / "de_symbols.tsv", sep="\t", index=False)
    approved = set(hgnc["symbol"])
    reactome = mechanism.load_reactome(a.refs)
    hallmark = mechanism.load_hallmark(a.refs)
    ora = mechanism.engine_ora(sym, reactome)
    hm = mechanism.prerank(sym, hallmark, permutations=a.permutations)
    tf = mechanism.ulm(sym.set_index("gene_id")["statistic"], mechanism.load_collectri(a.refs, approved))
    pg = mechanism.ulm(sym.set_index("gene_id")["statistic"], mechanism.load_progeny(a.refs, approved))
    for name, t in (("reactome_ora", ora), ("hallmark_gsea", hm), ("tf_collectri", tf), ("progeny", pg)):
        t.to_csv(out / f"{name}.tsv", sep="\t", index=False)
    label = meta.get("contrast_label", f"{meta['numerator']} vs {meta['denominator']}")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.6))
    h = hm.head(15).iloc[::-1]
    axes[0].barh(h["pathway"].str.replace("HALLMARK_", ""), h["nes"], color=np.where(h["nes"] > 0, "#C44E52", "#4C72B0"))
    axes[0].set_xlabel("NES (Hallmark)")
    axes[0].set_title("A  Top Hallmark programs")
    t = pd.concat([tf.nlargest(8, "score"), tf.nsmallest(8, "score")]).drop_duplicates("source").sort_values("score")
    axes[1].barh(t["source"], t["score"], color=np.where(t["score"] > 0, "#C44E52", "#4C72B0"))
    axes[1].set_xlabel("TF activity (ULM t)")
    axes[1].set_title("B  Top inferred TFs")
    p = pg.sort_values("score")
    axes[2].barh(p["source"], p["score"], color=np.where(p["score"] > 0, "#C44E52", "#4C72B0"))
    axes[2].set_xlabel("Pathway activity (ULM t)")
    axes[2].set_title("C  PROGENy pathways")
    fig.suptitle(f"{label} (research use only; scores are rankings, not calibrated p-values)", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "summary.png", dpi=200, bbox_inches="tight")
    report.update(genes_after_mapping=int(len(sym)), ora_significant=int((ora["padj"] < 0.05).sum()))
    (out / "validation.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
