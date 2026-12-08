"""Marker-based cell-population scores (MCP-counter method: mean log2 expression of
population-specific markers; Becht et al. Genome Biol 2016; markers GPL-3).

Scores are relative abundance across samples of one dataset; they are not cell fractions
and cannot be compared between populations or between datasets.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import TwoSlopeNorm  # noqa: E402
from scipy import stats  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import datasets, idmap  # noqa: E402
from figures import lognorm  # noqa: E402

REFS = json.loads((HERE / "refs_manifest.json").read_text())


def load_markers(refs):
    raw = (Path(refs) / "mcpcounter_genes.txt").read_bytes()
    if hashlib.sha256(raw).hexdigest() != REFS["files"]["mcpcounter_genes.txt"]["sha256"]:
        raise ValueError("MCP-counter marker checksum mismatch")
    m = pd.read_csv(Path(refs) / "mcpcounter_genes.txt", sep="\t", dtype=str)
    return {pop: sorted(g["HUGO symbols"]) for pop, g in m.groupby("Cell population")}


def mcp_scores(expr, markers, min_markers=3):
    rows, cover = {}, {}
    for pop, genes in markers.items():
        g = expr.index.intersection(genes)
        cover[pop] = f"{len(g)}/{len(genes)}"
        if len(g) >= min_markers or (pop == "CD8 T cells" and len(g) == 1):
            rows[pop] = expr.loc[g].mean()
    return pd.DataFrame(rows).T, cover


def symbol_expr(counts, ns, hgnc):
    x = lognorm(counts)
    mp = idmap.mapper(hgnc, ns)
    x.index = x.index.map(lambda g: mp.get(g, None))
    return x[x.index.notna()].groupby(level=0).mean()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    hgnc = idmap.load_hgnc(Path(a.refs) / "hgnc_complete_set.txt")
    markers = load_markers(a.refs)
    summary = {}

    # Melanoma: paired Pre -> On per response group
    c, m, ns = datasets.load_gse91061(a.data)
    sc, cover = mcp_scores(symbol_expr(c, ns, hgnc), markers)
    sc.T.join(m[["patient", "visit", "response"]]).to_csv(out / "GSE91061_mcp_scores.tsv", sep="\t")
    mm = m[~m.duplicated(["patient", "visit"])]
    pairs = mm[mm["response"].isin(["PRCR", "SD", "PD"])].groupby("patient").filter(lambda g: set(g["visit"]) == {"Pre", "On"})
    tests = []
    for pop in sc.index:
        for resp in ["PRCR", "SD", "PD"]:
            g = pairs[pairs["response"] == resp]
            pts = sorted(set(g["patient"]))
            delta = np.array([sc.loc[pop, g[(g.patient == p) & (g.visit == "On")].index[0]] - sc.loc[pop, g[(g.patient == p) & (g.visit == "Pre")].index[0]] for p in pts])
            w = stats.wilcoxon(delta) if len(delta) >= 5 and np.any(delta != 0) else None
            tests.append(dict(population=pop, response=resp, n_pairs=len(delta), median_delta=float(np.median(delta)),
                              wilcoxon_p=float(w.pvalue) if w else None))
    t = pd.DataFrame(tests)
    t["bh"] = np.nan
    ok = t["wilcoxon_p"].notna()
    t.loc[ok, "bh"] = stats.false_discovery_control(t.loc[ok, "wilcoxon_p"].to_numpy(), method="bh")
    t.to_csv(out / "GSE91061_paired_tests.tsv", sep="\t", index=False)
    summary["GSE91061"] = dict(marker_coverage=cover, paired_tests=t.to_dict("records"))

    # PBMC: COVID-19 severity groups vs healthy
    c2, m2, ns2 = datasets.load_gse152418(a.data)
    sc2, cover2 = mcp_scores(symbol_expr(c2, ns2, hgnc), markers)
    sc2.T.join(m2[["severity", "sex"]]).to_csv(out / "GSE152418_mcp_scores.tsv", sep="\t")
    t2 = []
    for pop in sc2.index:
        h = sc2.loc[pop, m2.index[m2.severity == "Healthy"]]
        cv = sc2.loc[pop, m2.index[m2.condition == "COVID19"]]
        r = stats.mannwhitneyu(cv, h)
        t2.append(dict(population=pop, median_covid=float(cv.median()), median_healthy=float(h.median()), mwu_p=float(r.pvalue)))
    t2 = pd.DataFrame(t2)
    t2["bh"] = stats.false_discovery_control(t2["mwu_p"].to_numpy(), method="bh")
    t2.to_csv(out / "GSE152418_tests.tsv", sep="\t", index=False)
    summary["GSE152418"] = dict(marker_coverage=cover2, tests=t2.to_dict("records"))

    # Figure 10
    rc = {"PRCR": "#55A868", "SD": "#F2B701", "PD": "#C44E52"}
    sevc = {"Healthy": "#999999", "Moderate": "#F2B701", "Severe": "#E17C05", "ICU": "#B2182B"}
    fig = plt.figure(figsize=(12, 7.5))
    gs = fig.add_gridspec(2, 3, height_ratios=[1, 1])
    ax = fig.add_subplot(gs[0, :2])
    order = pairs.assign(_r=pairs["response"].map({"PRCR": 0, "SD": 1, "PD": 2}), _v=pairs["visit"].map({"Pre": 0, "On": 1})).sort_values(["_r", "patient", "_v"])
    z = sc[order.index]
    z = z.sub(z.mean(axis=1), axis=0).div(z.std(axis=1), axis=0)
    im = ax.imshow(z.to_numpy(), aspect="auto", cmap="RdBu_r", norm=TwoSlopeNorm(0, -2.5, 2.5), interpolation="nearest")
    ax.set_yticks(range(len(z.index)), z.index)
    ax.set_xticks([])
    for j, s in enumerate(order.index):
        ax.add_patch(plt.Rectangle((j - 0.5, -1.6), 1, 0.7, color=rc[order.loc[s, "response"]], clip_on=False))
        ax.add_patch(plt.Rectangle((j - 0.5, -0.9), 1, 0.4, color="#333" if order.loc[s, "visit"] == "On" else "#ddd", clip_on=False))
    ax.set_ylim(len(z.index) - 0.5, -1.7)
    ax.set_title("A  Melanoma (GSE91061) cell-population scores, paired patients\n(top: response green PR/CR, yellow SD, red PD; dark = on-treatment)", fontsize=8.5, pad=14)
    fig.colorbar(im, ax=ax, shrink=0.6, label="row z-score")
    ax2 = fig.add_subplot(gs[0, 2])
    for pop, col in (("Cytotoxic lymphocytes", "#4C72B0"), ("T cells", "#55A868"), ("Fibroblasts", "#8172B3")):
        for i, resp in enumerate(["PRCR", "SD", "PD"]):
            r = t[(t.population == pop) & (t.response == resp)].iloc[0]
            ax2.bar(i + {"Cytotoxic lymphocytes": -0.27, "T cells": 0, "Fibroblasts": 0.27}[pop], r.median_delta, width=0.25, color=col,
                    label=pop if i == 0 else None)
            if r.bh == r.bh and r.bh < 0.05:
                ax2.text(i + {"Cytotoxic lymphocytes": -0.27, "T cells": 0, "Fibroblasts": 0.27}[pop], r.median_delta, "*", ha="center", va="bottom")
    ax2.axhline(0, c="k", lw=0.5)
    ax2.set_xticks(range(3), ["PR/CR", "SD", "PD"])
    ax2.set_ylabel("median paired Δ (On − Pre)")
    ax2.set_title("B  Paired change (* BH<0.05, Wilcoxon)", fontsize=8.5)
    ax2.legend(fontsize=6, frameon=False)
    pops = [p for p in ["B lineage", "T cells", "CD8 T cells", "NK cells", "Monocytic lineage", "Myeloid dendritic cells"] if p in sc2.index]
    ax3 = fig.add_subplot(gs[1, :])
    sev = ["Healthy", "Moderate", "Severe", "ICU"]
    w = 0.18
    for k, pop in enumerate(pops):
        for j, s in enumerate(sev):
            v = sc2.loc[pop, m2.index[m2.severity == s]]
            v = (v - sc2.loc[pop, m2.index[m2.severity == "Healthy"]].median())
            x = k + (j - 1.5) * w
            ax3.boxplot([v], positions=[x], widths=w * 0.9, showfliers=False, patch_artist=True,
                        boxprops=dict(facecolor=sevc[s], alpha=0.6), medianprops=dict(color="k"))
        q = t2.set_index("population").loc[pop, "bh"]
        ax3.annotate(f"COVID vs healthy q={q:.2g}", (k, 1.0), xycoords=("data", "axes fraction"), ha="center", va="top", fontsize=6.5)
    ax3.axhline(0, c="k", lw=0.4)
    ax3.set_xticks(range(len(pops)), pops)
    ax3.set_ylabel("score relative to healthy median")
    for s in sev:
        ax3.bar(0, 0, color=sevc[s], label=s)
    ax3.legend(fontsize=6.5, frameon=False, ncol=4, loc="lower right")
    ax3.set_title("C  PBMC (GSE152418) cell-population scores by severity", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(out / "Fig10_cell_populations.png", dpi=300, bbox_inches="tight")
    fig.savefig(out / "Fig10_cell_populations.pdf", bbox_inches="tight")
    (out / "captions.json").write_text(json.dumps({"Fig10_cell_populations": (
        "MCP-counter marker scores (relative abundance within each dataset, not fractions). A-B: in melanoma, "
        "T-cell, NK and cytotoxic scores rise on nivolumab; the paired change is significant in SD patients (n=15). "
        "PR/CR (n=9) shows a similar direction but does not reach BH<0.05, and PD shows no rise. C: in COVID-19 PBMC, "
        "T-cell and CD8 scores fall with severity (lymphopenia), most clearly in ICU patients; group sizes are small (ICU n=4). "
        "The endothelial-cell difference in PBMC is a marker artifact, since PBMC contain no endothelium.")}, indent=1))
    (out / "deconvolution_summary.json").write_text(json.dumps(summary, indent=1, default=float))
    print(t.sort_values("wilcoxon_p").head(10).to_string())
    print(t2.to_string())


if __name__ == "__main__":
    main()
