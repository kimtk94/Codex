"""Customer entry point for the expression-table tier.

    python -B real_data/customer_run.py --counts counts.tsv --samples samples.tsv \
        --project project.json --refs <reference folder> --output <new folder>

counts.tsv   genes x samples raw integer counts; first column = gene ID (HGNC symbol, Ensembl
             gene ID with or without version, or Entrez ID; detected automatically). TSV or CSV.
samples.tsv  one row per sample; column "sample_id" plus any design columns (condition, sex, patient ...).
project.json {"project": "name", "species": "Homo sapiens",
              "contrasts": [{"id": "Treated_vs_Control", "factor": "condition",
                             "numerator": "Treated", "denominator": "Control",
                             "covariates": ["sex"], "paired_by": null, "filter": {}}]}
Output: validation.json, per-contrast tables, figures/, report.html. The output folder must be new.
"""
import argparse
import base64
import html
import json
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import de, deconvolution, idmap, mechanism  # noqa: E402
from figures import heat, lognorm, pca  # noqa: E402

LIMITS = [
    "Research use only. No clinical, diagnostic or causal claims.",
    "TF and pathway activities are footprint inferences from target-gene expression, not measured activity.",
    "GSEA and activity statistics ignore inter-gene correlation and are anti-conservative; read them as rankings.",
    "Cell-population scores are relative within this dataset, not cell fractions.",
    "CollecTRI and PROGENy are used under academic terms; commercial use needs a license review.",
]


class InputError(ValueError):
    pass


def detect_namespace(ids):
    ids = pd.Index(ids).astype(str)
    if (ids.str.match(r"^ENSG\d{11}(\.\d+)?$")).mean() > 0.9:
        return "Ensembl_gene"
    if (ids.str.match(r"^\d+$")).mean() > 0.9:
        return "Entrez_gene"
    return "HGNC_symbol"


def read_table(path):
    sep = "," if str(path).lower().endswith((".csv", ".csv.gz")) else "\t"
    return pd.read_csv(path, sep=sep)


def validate(counts_raw, samples, project):
    errs, warns = [], []
    if project.get("species") != "Homo sapiens":
        errs.append("species must be 'Homo sapiens' (other species are not supported yet)")
    if "sample_id" not in samples.columns:
        errs.append("samples table needs a 'sample_id' column")
        raise InputError("; ".join(errs))
    counts = counts_raw.set_index(counts_raw.columns[0])
    counts.index = counts.index.astype(str)
    sid = samples["sample_id"].astype(str)
    if sid.duplicated().any():
        errs.append(f"duplicated sample_id: {sorted(sid[sid.duplicated()])[:5]}")
    missing = sorted(set(sid) - set(counts.columns.astype(str)))
    extra = sorted(set(counts.columns.astype(str)) - set(sid))
    if missing:
        errs.append(f"samples missing from the count table: {missing[:10]}")
    if extra:
        warns.append(f"count columns not in the samples table are ignored: {extra[:10]}")
    counts = counts[[s for s in sid if s in counts.columns]]
    num = counts.apply(pd.to_numeric, errors="coerce")
    if num.isna().any().any():
        errs.append(f"{int(num.isna().sum().sum())} non-numeric or empty count cells")
    elif (num < 0).any().any():
        errs.append("negative counts")
    elif not (num == num.round()).all().all():
        errs.append("counts must be raw integers (TPM/FPKM/normalized values are not accepted for DE)")
    ns = detect_namespace(counts.index)
    if ns == "Ensembl_gene":
        counts.index = counts.index.str.replace(r"\.\d+$", "", regex=True)
    if counts.index.duplicated().any():
        errs.append(f"{int(counts.index.duplicated().sum())} duplicated gene IDs")
    if len(counts) < 10000:
        warns.append(f"only {len(counts)} genes; a whole-transcriptome table is expected")
    smeta = samples.assign(sample_id=sid).set_index("sample_id")
    for c in project.get("contrasts", []):
        for k in ("id", "factor", "numerator", "denominator"):
            if not c.get(k):
                errs.append(f"contrast missing '{k}': {c}")
        cols = [c.get("factor")] + list(c.get("covariates", [])) + ([c["paired_by"]] if c.get("paired_by") else []) + list(c.get("filter", {}))
        for col in cols:
            if col and col not in smeta.columns:
                errs.append(f"contrast {c.get('id')}: column '{col}' not in samples table")
        if errs:
            continue
        m = smeta
        for col, allowed in c.get("filter", {}).items():
            m = m[m[col].isin(allowed)]
        n = m[c["factor"]].value_counts()
        for g in (c["numerator"], c["denominator"]):
            if n.get(g, 0) < 2:
                errs.append(f"contrast {c['id']}: group '{g}' has {n.get(g, 0)} samples (need >= 2)")
            elif n.get(g, 0) < 3:
                warns.append(f"contrast {c['id']}: group '{g}' has only {n.get(g, 0)} samples; results will be fragile")
    if not project.get("contrasts"):
        errs.append("project.json needs at least one contrast")
    if errs:
        raise InputError("; ".join(errs))
    lib = num.sum()
    if (lib < 1e6).any():
        warns.append(f"samples with < 1M assigned reads: {list(lib.index[lib < 1e6])[:10]}")
    return num.astype("int64").set_axis(counts.index), smeta, ns, warns


def img(p):
    return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()


def barh(ax, df, label, value, title, n=10):
    d = pd.concat([df.nlargest(n, value), df.nsmallest(n, value)]).drop_duplicates(label).sort_values(value)
    ax.barh(d[label].str.replace("HALLMARK_", ""), d[value], color=np.where(d[value] > 0, "#C44E52", "#4C72B0"))
    ax.axvline(0, c="k", lw=0.5)
    ax.set_title(title, fontsize=9)
    ax.tick_params(axis="y", labelsize=6.5)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--counts", required=True)
    ap.add_argument("--samples", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--permutations", type=int, default=1000)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    (out / "figures").mkdir()
    project = json.loads(Path(a.project).read_text())
    try:
        counts, smeta, ns, warns = validate(read_table(a.counts), read_table(a.samples), project)
    except InputError as e:
        (out / "validation.json").write_text(json.dumps(dict(status="REJECTED", errors=str(e).split("; ")), indent=1))
        print("REJECTED:", e)
        sys.exit(2)
    val = dict(status="ACCEPTED", genes=int(len(counts)), samples=int(counts.shape[1]), id_namespace=ns, warnings=warns,
               library_sizes={k: int(v) for k, v in counts.sum().items()})
    hgnc = idmap.load_hgnc(Path(a.refs) / "hgnc_complete_set.txt")
    approved = set(hgnc["symbol"])
    reactome, hallmark = mechanism.load_reactome(a.refs), mechanism.load_hallmark(a.refs)
    collectri, progeny = mechanism.load_collectri(a.refs, approved), mechanism.load_progeny(a.refs, approved)
    markers = deconvolution.load_markers(a.refs)

    # whole-dataset QC: PCA and cell-population scores
    expr = lognorm(counts)
    mp = idmap.mapper(hgnc, ns)
    sym = expr.copy()
    sym.index = sym.index.map(lambda g: mp.get(g, None))
    sym = sym[sym.index.notna()].groupby(level=0).mean()
    pc, var = pca(expr)
    first = project["contrasts"][0]["factor"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), gridspec_kw={"width_ratios": [1, 1.4]})
    for i, (lvl, g) in enumerate(smeta.groupby(first)):
        axes[0].scatter(pc.loc[g.index, "PC1"], pc.loc[g.index, "PC2"], s=30, label=str(lvl), color=plt.cm.tab10(i), edgecolor="k", linewidth=0.3)
    axes[0].set_xlabel(f"PC1 ({var[0]*100:.0f}%)")
    axes[0].set_ylabel(f"PC2 ({var[1]*100:.0f}%)")
    axes[0].legend(fontsize=7, frameon=False)
    axes[0].set_title(f"A  Sample PCA (colored by {first})", fontsize=9)
    sc, cover = deconvolution.mcp_scores(sym, markers)
    order = smeta.sort_values(first).index
    z = sc[order]
    z = z.sub(z.mean(axis=1), axis=0).div(z.std(axis=1).replace(0, np.nan), axis=0)
    im = axes[1].imshow(z.to_numpy(), aspect="auto", cmap="RdBu_r", vmin=-2.5, vmax=2.5, interpolation="nearest")
    axes[1].set_yticks(range(len(z.index)), z.index, fontsize=7)
    if len(order) <= 40:
        axes[1].set_xticks(range(len(order)), order, rotation=90, fontsize=6)
    else:
        axes[1].set_xticks([])
        axes[1].set_xlabel(f"{len(order)} samples, ordered by {first}")
    axes[1].set_title("B  Cell-population scores (MCP-counter, row z-score)", fontsize=9)
    fig.colorbar(im, ax=axes[1], shrink=0.7)
    fig.tight_layout()
    fig.savefig(out / "figures" / "QC_PCA_cells.png", dpi=200, bbox_inches="tight")
    plt.close(fig)
    sc.T.join(smeta).to_csv(out / "cell_population_scores.tsv", sep="\t")

    summary, figs = {}, [("QC_PCA_cells", "Sample structure and relative cell-population scores across all samples.")]
    allh, allt = {}, {}
    for c in project["contrasts"]:
        spec = dict(c, covariates=list(c.get("covariates", [])))
        m = smeta.copy()
        if c.get("paired_by"):
            m["patient"] = m[c["paired_by"]].astype(str)
            spec["paired"] = True
            spec["covariates"] = ["patient"] + [x for x in spec["covariates"] if x != c["paired_by"]]
        res, _, used, info = de.run_deseq(counts, m, spec)
        symt, mapinfo = idmap.to_symbols(res, hgnc, ns)
        cid = re.sub(r"[^A-Za-z0-9_.-]", "_", c["id"])
        symt.to_csv(out / f"{cid}.de.tsv", sep="\t", index=False)
        ora = mechanism.engine_ora(symt, reactome)
        hm = mechanism.prerank(symt, hallmark, permutations=a.permutations)
        rg = mechanism.prerank(symt, reactome, permutations=a.permutations)
        st = symt.set_index("gene_id")["statistic"]
        tf, pg = mechanism.ulm(st, collectri), mechanism.ulm(st, progeny)
        for name, t in (("reactome_ora", ora), ("hallmark_gsea", hm), ("reactome_gsea", rg), ("tf_collectri", tf), ("progeny", pg)):
            t.to_csv(out / f"{cid}.{name}.tsv", sep="\t", index=False)
        allh[c["id"]], allt[c["id"]] = hm.set_index("pathway")["nes"], tf.set_index("source")["score"]
        sig = (symt["padj"] < 0.05) & (symt["log2fc"].abs() >= 1)
        fig, axes = plt.subplots(1, 4, figsize=(17, 4.6))
        y = -np.log10(symt["pvalue"].clip(lower=1e-300))
        axes[0].scatter(symt["log2fc"], y, s=3, linewidths=0, rasterized=True,
                        c=np.where(~sig, "#CCCCCC", np.where(symt["log2fc"] > 0, "#C44E52", "#4C72B0")))
        for _, r in symt[sig].assign(y=y[sig]).nlargest(10, "y").iterrows():
            axes[0].annotate(r["gene_id"], (r["log2fc"], r["y"]), fontsize=6)
        axes[0].set_xlabel("log2 fold change")
        axes[0].set_ylabel("-log10 p")
        axes[0].set_title(f"A  {c['numerator']} vs {c['denominator']}: ↑{int((sig & (symt.log2fc > 0)).sum())} ↓{int((sig & (symt.log2fc < 0)).sum())}", fontsize=9)
        barh(axes[1], hm, "pathway", "nes", "B  Hallmark GSEA (NES)", 8)
        barh(axes[2], tf, "source", "score", "C  TF activity (CollecTRI)", 8)
        barh(axes[3], pg, "source", "score", "D  Pathway activity (PROGENy)", 7)
        fig.tight_layout()
        fig.savefig(out / "figures" / f"{cid}.png", dpi=200, bbox_inches="tight")
        plt.close(fig)
        figs.append((cid, f"{c['numerator']} vs {c['denominator']} ({info['design']}, n={info['groups']}). "
                          "Volcano (padj<0.05, |log2FC|≥1), top Hallmark programs, inferred TFs and PROGENy pathways."))
        summary[c["id"]] = dict(de=info, mapping=mapinfo, n_deg=int(sig.sum()), ora_significant=int((ora["padj"] < 0.05).sum()),
                                top_hallmark=hm.head(5)[["pathway", "nes", "fdr"]].to_dict("records"),
                                top_tf=tf.head(5)[["source", "score"]].to_dict("records"))
    if len(project["contrasts"]) > 1:
        H, T = pd.DataFrame(allh), pd.DataFrame(allt)
        H = H.loc[H.abs().max(axis=1).nlargest(25).index]
        T = T.loc[T.abs().max(axis=1).nlargest(25).index]
        fig, axes = plt.subplots(1, 2, figsize=(12, 7))
        for ax, M, t in ((axes[0], H, "Hallmark NES"), (axes[1], T, "TF activity")):
            M.index = M.index.str.replace("HALLMARK_", "")
            v = np.nanpercentile(np.abs(M.to_numpy()), 98)
            ax.imshow(M.to_numpy(), aspect="auto", cmap="RdBu_r", vmin=-v, vmax=v)
            ax.set_yticks(range(len(M.index)), M.index, fontsize=6.5)
            ax.set_xticks(range(len(M.columns)), M.columns, rotation=45, ha="right", fontsize=7)
            ax.set_title(t, fontsize=9)
        fig.tight_layout()
        fig.savefig(out / "figures" / "contrast_comparison.png", dpi=200, bbox_inches="tight")
        plt.close(fig)
        figs.append(("contrast_comparison", "Programs and TFs compared across all contrasts (top 25 by absolute value)."))
    val["contrasts"] = summary
    (out / "validation.json").write_text(json.dumps(val, indent=1, default=float))
    e = html.escape
    rows = "".join(f"<tr><td>{e(k)}</td><td>{e(str(v['de']['groups']))}</td><td>{e(v['de']['design'])}</td><td>{v['de']['genes_tested']}</td>"
                   f"<td>{v['n_deg']}</td><td>{v['ora_significant']}</td><td>{e(', '.join(h['pathway'].replace('HALLMARK_', '') for h in v['top_hallmark'][:3]))}</td>"
                   f"<td>{e(', '.join(t['source'] for t in v['top_tf'][:3]))}</td></tr>" for k, v in summary.items())
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{e(project.get('project', 'OmicsMechanism'))} report</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>body{{font-family:system-ui,sans-serif;max-width:1150px;margin:auto;padding:16px;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:13px}}td,th{{border:1px solid #ddd;padding:4px 6px;text-align:left}}th{{background:#f3f3f3}}
img{{max-width:100%}}figure{{margin:20px 0;border-top:1px solid #eee;padding-top:8px}}figcaption{{font-size:13px;color:#444}}.w{{color:#9a6700}}</style></head><body>
<h1>{e(project.get('project', 'OmicsMechanism'))}: expression-table analysis</h1>
<p>Input: {val['genes']} genes × {val['samples']} samples; gene IDs detected as {e(ns)}. Research use only.</p>
{''.join(f'<p class="w">Warning: {e(w)}</p>' for w in warns)}
<h2>Summary</h2><table><tr><th>Contrast</th><th>n</th><th>Design</th><th>Genes tested</th><th>DEGs</th><th>Reactome ORA q&lt;0.05</th><th>Top programs</th><th>Top TFs</th></tr>{rows}</table>
<h2>Figures</h2>{''.join(f"<figure><img src='{img(out / 'figures' / (k + '.png'))}'><figcaption>{e(v)}</figcaption></figure>" for k, v in figs)}
<h2>Methods</h2><p>PyDESeq2 Wald test (unshrunk log2FC, BH); HGNC ID mapping; OmicsMechanism engine ORA on Reactome 98; gseapy preranked GSEA (Hallmark v2026.2, Reactome; seed 7, {a.permutations} permutations); ULM footprints on CollecTRI and PROGENy; MCP-counter marker scores. All result tables are in this folder as TSV files.</p>
<h2>Limitations</h2><ul>{''.join(f'<li>{e(x)}</li>' for x in LIMITS)}</ul></body></html>"""
    (out / "report.html").write_text(doc, encoding="utf-8")
    print(json.dumps({k: dict(n_deg=v["n_deg"], top_tf=[t["source"] for t in v["top_tf"][:3]]) for k, v in summary.items()}, indent=1))


if __name__ == "__main__":
    main()
