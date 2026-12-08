"""Publication-style figures for the real-data workflow (matplotlib only)."""
import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import TwoSlopeNorm  # noqa: E402
from adjustText import adjust_text  # noqa: E402
from scipy.cluster.hierarchy import leaves_list, linkage  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import datasets, idmap, mechanism  # noqa: E402

plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.titlesize": 9, "axes.labelsize": 8,
                     "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 300, "figure.dpi": 110})
SPEC = json.loads((HERE / "contrasts.json").read_text())["contrasts"]
IDS = [c["id"] for c in SPEC]
LABEL = {"NHBE_SARS2": "NHBE SARS-CoV-2", "Calu3_SARS2": "Calu-3 SARS-CoV-2", "A549ACE2_SARS2": "A549-ACE2 SARS-CoV-2",
         "A549ACE2_Rux_vs_SARS2": "A549-ACE2 +Rux vs SARS-CoV-2", "NHBE_IFNB6h": "NHBE IFN-β 6h (control)",
         "PBMC_COVID": "PBMC COVID-19 vs healthy", "Melanoma_OnPre_PRCR": "Melanoma On vs Pre (PR/CR)",
         "Melanoma_OnPre_PD": "Melanoma On vs Pre (PD)", "Melanoma_Pre_PRCR_vs_PD": "Melanoma Pre: PR/CR vs PD"}
STUDY = {"GSE147507": "Blanco-Melo 2020 Cell", "GSE152418": "Arunachalam 2020 Science", "GSE91061": "Riaz 2017 Cell"}
STUDY_COLOR = {"GSE147507": "#4C72B0", "GSE152418": "#C44E52", "GSE91061": "#55A868"}
CMAP = "RdBu_r"


def save(fig, out, name):
    fig.savefig(out / f"{name}.png", bbox_inches="tight")
    fig.savefig(out / f"{name}.pdf", bbox_inches="tight")
    plt.close(fig)


def lognorm(counts):
    c = counts[(counts >= 10).sum(axis=1) >= 3]
    logc = np.log(c.replace(0, np.nan))
    ref = logc.mean(axis=1)
    sf = np.exp((logc.sub(ref, axis=0)).median(axis=0))
    return np.log2(c / sf + 1)


def pca(x, n=2):
    v = x.loc[x.var(axis=1).sort_values(ascending=False).index[:2000]]
    z = v.sub(v.mean(axis=1), axis=0).T.to_numpy()
    u, s, vt = np.linalg.svd(z, full_matrices=False)
    var = s ** 2 / (s ** 2).sum()
    return pd.DataFrame(u[:, :n] * s[:n], index=v.columns, columns=["PC1", "PC2"]), var[:n]


def table(mech, kind, key, val):
    cols = {}
    for cid in IDS:
        d = pd.read_csv(mech / f"{cid}.{kind}.tsv", sep="\t")
        cols[cid] = d.set_index(key)[val]
    return pd.DataFrame(cols)


def heat(ax, m, sig=None, vlim=None, xt=True):
    vlim = vlim or np.nanpercentile(np.abs(m.to_numpy()), 98)
    im = ax.imshow(m.to_numpy(), aspect="auto", cmap=CMAP, norm=TwoSlopeNorm(0, -vlim, vlim), interpolation="nearest")
    ax.set_yticks(range(len(m.index)), m.index)
    if xt:
        ax.set_xticks(range(len(m.columns)), [LABEL.get(c, c) for c in m.columns], rotation=55, ha="right")
    if sig is not None:
        for i, r in enumerate(m.index):
            for j, c in enumerate(m.columns):
                q = sig.loc[r, c] if r in sig.index else np.nan
                if pd.notna(q) and q < 0.05:
                    ax.text(j, i, "*" if q >= 0.001 else "**", ha="center", va="center", fontsize=6, color="k")
    for j, c in enumerate(m.columns):
        ds = next(s["dataset"] for s in SPEC if s["id"] == c)
        ax.add_patch(plt.Rectangle((j - 0.5, -1.4), 1, 0.7, color=STUDY_COLOR[ds], clip_on=False))
    ax.set_ylim(len(m.index) - 0.5, -1.5)
    ax.spines[:].set_visible(False)
    return im


def cluster_rows(m):
    if len(m) < 3:
        return m
    return m.iloc[leaves_list(linkage(m.fillna(0).to_numpy(), "average", metric="correlation"))]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--de", required=True)
    ap.add_argument("--mech", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    de_dir, mech = Path(a.de), Path(a.mech)
    hgnc = idmap.load_hgnc(Path(a.refs) / "hgnc_complete_set.txt")
    hallmark = mechanism.load_hallmark(a.refs)
    raw = {k: f(a.data) for k, f in datasets.LOADERS.items()}
    norm = {}
    for k, (c, m, ns) in raw.items():
        x = lognorm(c)
        mp = idmap.mapper(hgnc, ns)
        x.index = x.index.map(lambda g: mp.get(g, None))
        x = x[x.index.notna()]
        norm[k] = x.groupby(level=0).mean()
    captions = {}

    # Fig 1: PCA per study
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4))
    c, m, _ = raw["GSE147507"]
    keep = m["cell"].isin(["NHBE", "Calu3", "A549-ACE2"]) & m["series"].isin(["Series1", "Series7", "Series16", "Series9"])
    sub = norm["GSE147507"][m.index[keep]]
    # remove cell-line/series baseline: center each gene within its series' mock samples
    sub = sub.loc[sub.var(axis=1) > 0].copy()
    for ser, g in m[keep].groupby("series"):
        mock = g.index[g["condition"] == "Mock"]
        sub[g.index] = sub[g.index].sub(sub[mock].mean(axis=1), axis=0)
    pc, var = pca(sub)
    mm = m[keep]
    marker = {"NHBE": "o", "Calu3": "s", "A549-ACE2": "^"}
    cond_color = {"Mock": "#999999", "SARS-CoV-2": "#C44E52", "SARS-CoV-2_Rux": "#8172B3", "IAV": "#DD8452",
                  "IAVdNS1": "#937860", "IFNB_4h": "#64B5CD", "IFNB_6h": "#4C72B0", "IFNB_12h": "#1F3B73"}
    for (cell, cond), g in mm.groupby(["cell", "condition"]):
        axes[0].scatter(pc.loc[g.index, "PC1"], pc.loc[g.index, "PC2"], marker=marker[cell], c=cond_color[cond], s=28,
                        edgecolor="k", linewidth=0.3, label=f"{cell} {cond}")
    axes[0].legend(fontsize=5.5, frameon=False, ncol=2, loc="best")
    axes[0].set_title("A  GSE147507 (centered on each series' mock)")
    c, m, _ = raw["GSE152418"]
    pc, var2 = pca(norm["GSE152418"])
    sev_color = {"Healthy": "#999999", "Moderate": "#F2B701", "Severe": "#E17C05", "ICU": "#B2182B", "Convalescent": "#4C72B0"}
    for s, g in m.groupby("severity"):
        axes[1].scatter(pc.loc[g.index, "PC1"], pc.loc[g.index, "PC2"], c=sev_color[s], s=28, edgecolor="k", linewidth=0.3, label=s)
    axes[1].legend(fontsize=6, frameon=False)
    axes[1].set_title("B  GSE152418 PBMC (Arunachalam 2020)")
    c, m, _ = raw["GSE91061"]
    pc, var3 = pca(norm["GSE91061"])
    rc = {"PRCR": "#55A868", "SD": "#F2B701", "PD": "#C44E52", "UNK": "#BBBBBB"}
    for (v, r), g in m.groupby(["visit", "response"]):
        axes[2].scatter(pc.loc[g.index, "PC1"], pc.loc[g.index, "PC2"], c=rc[r], marker="o" if v == "Pre" else "D",
                        s=22, edgecolor="k", linewidth=0.3, label=f"{v} {r}")
    axes[2].legend(fontsize=5.5, frameon=False, ncol=2)
    axes[2].set_title("C  GSE91061 melanoma (Riaz 2017)")
    for ax, v in zip(axes, (var, var2, var3)):
        ax.set_xlabel(f"PC1 ({v[0]*100:.0f}%)")
        ax.set_ylabel(f"PC2 ({v[1]*100:.0f}%)")
    fig.tight_layout()
    save(fig, out, "Fig1_PCA")
    captions["Fig1_PCA"] = "Sample structure (top-2000 variable genes, median-of-ratios log2). GSE147507 is centered on each series' mock samples, so PC1 shows the shared infection/IFN response rather than cell-line identity. PBMC and melanoma show weaker, continuous structure, as expected for patient samples."

    # Fig 2: volcanoes
    show = ["NHBE_SARS2", "Calu3_SARS2", "A549ACE2_Rux_vs_SARS2", "PBMC_COVID", "Melanoma_OnPre_PRCR", "Melanoma_Pre_PRCR_vs_PD"]
    fig, axes = plt.subplots(2, 3, figsize=(11, 6.6))
    for ax, cid, tag in zip(axes.flat, show, "ABCDEF"):
        d = pd.read_csv(de_dir / f"{cid}.de.tsv", sep="\t")
        y = -np.log10(d["pvalue"].clip(lower=1e-300))
        sig = (d["padj"] < 0.05) & (d["log2fc"].abs() >= 1)
        col = np.where(~sig, "#CCCCCC", np.where(d["log2fc"] > 0, "#C44E52", "#4C72B0"))
        ax.scatter(d["log2fc"], y, c=col, s=3, linewidths=0, rasterized=True)
        top = d[sig].assign(y=y[sig], r=y[sig] * d.loc[sig, "log2fc"].abs()).sort_values("r", ascending=False).head(10)
        texts = [ax.text(r["log2fc"], r["y"], r["gene_id"], fontsize=5.5) for _, r in top.iterrows()]
        adjust_text(texts, ax=ax, arrowprops=dict(arrowstyle="-", lw=0.3, color="#555"))
        ax.axvline(-1, ls=":", c="k", lw=0.5)
        ax.axvline(1, ls=":", c="k", lw=0.5)
        nu, nd = int((sig & (d["log2fc"] > 0)).sum()), int((sig & (d["log2fc"] < 0)).sum())
        ax.set_title(f"{tag}  {LABEL[cid]}\n↑{nu}  ↓{nd} (padj<0.05, |log2FC|≥1)")
        ax.set_xlabel("log2 fold change")
        ax.set_ylabel("-log10 p")
    fig.tight_layout()
    save(fig, out, "Fig2_volcano")
    captions["Fig2_volcano"] = "Differential expression (PyDESeq2 Wald, unshrunk log2FC; BH; p floored at 1e-300). Infected cell lines show ISGs and chemokines; ruxolitinib suppresses ISGs; PBMC shows plasmablast/cell-cycle genes; in responders on treatment melanocyte genes (PRAME, PMEL, MLANA) fall, consistent with tumor regression in the biopsy."

    # Fig 3: Hallmark NES heatmap
    nes = table(mech, "hallmark_gsea", "pathway", "nes")
    fdr = table(mech, "hallmark_gsea", "pathway", "fdr")
    keep = fdr.lt(0.05).sum(axis=1) >= 2
    m3 = cluster_rows(nes[keep])
    m3.index = m3.index.str.replace("HALLMARK_", "")
    f3 = fdr.loc[keep]
    f3.index = f3.index.str.replace("HALLMARK_", "")
    fig, ax = plt.subplots(figsize=(6.2, 0.19 * len(m3) + 2.4))
    im = heat(ax, m3, f3, vlim=3)
    fig.colorbar(im, ax=ax, shrink=0.35, label="NES (preranked GSEA)")
    ax.set_title("Hallmark programs across 9 contrasts and 3 studies\n(* FDR<0.05, ** FDR<0.001; top bar = study)", pad=18)
    save(fig, out, "Fig3_hallmark_heatmap")
    captions["Fig3_hallmark_heatmap"] = "IFN-α/γ and TNF-α/NF-κB programs are induced by SARS-CoV-2 in all three cell lines, reproduced by direct IFN-β, reversed by ruxolitinib, raised in COVID-19 PBMC and induced on treatment in melanoma responders. PBMC is dominated by proliferation (E2F/G2M; plasmablasts). gseapy gene-set permutation is anti-conservative under gene correlation (non-responder melanoma has 0 DEGs but many starred sets), so stars indicate ranking, not calibrated significance."

    # Fig 4: TF activity
    tf = table(mech, "tf_collectri", "source", "score")
    tq = table(mech, "tf_collectri", "source", "padj")
    top = set()
    for cid in IDS:
        top |= set(tf[cid].abs().sort_values(ascending=False).head(6).index)
    top |= {"STAT1", "STAT2", "IRF9", "IRF1", "NFKB1", "RELA", "E2F1", "MYC", "SPI1"} & set(tf.index)
    m4 = cluster_rows(tf.loc[sorted(top)])
    fig, ax = plt.subplots(figsize=(6.2, 0.19 * len(m4) + 2.4))
    im = heat(ax, m4, tq.loc[m4.index])
    fig.colorbar(im, ax=ax, shrink=0.35, label="TF activity (ULM t, CollecTRI)")
    ax.set_title("Inferred transcription-factor activity (footprint, not observed)", pad=18)
    save(fig, out, "Fig4_TF_activity")
    captions["Fig4_TF_activity"] = "CollecTRI footprint ULM on the Wald statistic. STAT1/STAT2/IRF9/IRF1 (ISGF3 axis) rank first in infected Calu-3 and A549-ACE2 and in IFN-β control, and invert under ruxolitinib; NHBE is NF-κB-dominated. Gene-level t-values are not calibrated for inter-gene correlation; use as ranking."

    # Fig 5: PROGENy
    pg = table(mech, "progeny", "source", "score")
    pq = table(mech, "progeny", "source", "padj")
    m5 = cluster_rows(pg)
    fig, ax = plt.subplots(figsize=(6.2, 0.22 * len(m5) + 2.4))
    im = heat(ax, m5, pq.loc[m5.index])
    fig.colorbar(im, ax=ax, shrink=0.4, label="Pathway activity (ULM t, PROGENy top500)")
    ax.set_title("PROGENy signalling pathway activity", pad=18)
    save(fig, out, "Fig5_PROGENy")
    captions["Fig5_PROGENy"] = "PROGENy footprint (top 500 genes per pathway, ULM on the Wald statistic). Gene-level t-values ignore inter-gene correlation, so the stars are anti-conservative; read them as a ranking."

    # Fig 6: concordance
    st = {}
    for cid in IDS:
        d = pd.read_csv(de_dir / f"{cid}.de.tsv", sep="\t").set_index("gene_id")
        st[cid] = d["statistic"]
    st = pd.DataFrame(st)
    rho = st.corr(method="spearman", min_periods=5000)
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6), gridspec_kw={"width_ratios": [1.1, 1]})
    im = axes[0].imshow(rho.to_numpy(), cmap=CMAP, vmin=-1, vmax=1)
    axes[0].set_xticks(range(len(IDS)), [LABEL[c] for c in IDS], rotation=55, ha="right")
    axes[0].set_yticks(range(len(IDS)), [LABEL[c] for c in IDS])
    for i in range(len(IDS)):
        for j in range(len(IDS)):
            axes[0].text(j, i, f"{rho.iloc[i, j]:.2f}", ha="center", va="center", fontsize=5.5)
    fig.colorbar(im, ax=axes[0], shrink=0.7, label="Spearman ρ of Wald statistics")
    axes[0].set_title("A  Gene-level concordance between contrasts")
    isg = set(hallmark["HALLMARK_INTERFERON_ALPHA_RESPONSE"])
    a_ = pd.read_csv(de_dir / "A549ACE2_SARS2.de.tsv", sep="\t").set_index("gene_id")["log2fc"]
    b_ = pd.read_csv(de_dir / "A549ACE2_Rux_vs_SARS2.de.tsv", sep="\t").set_index("gene_id")["log2fc"]
    j = a_.index.intersection(b_.index)
    is_isg = j.isin(list(isg))
    axes[1].scatter(a_[j][~is_isg], b_[j][~is_isg], s=3, c="#CCCCCC", linewidths=0, rasterized=True, label="other genes")
    axes[1].scatter(a_[j][is_isg], b_[j][is_isg], s=12, c="#C44E52", edgecolor="k", linewidth=0.2, label="Hallmark IFN-α genes")
    for g in ["IFIT1", "IFIT2", "IFIT3", "MX1", "OAS1", "ISG15", "IFI6", "RSAD2"]:
        if g in j:
            axes[1].annotate(g, (a_[g], b_[g]), fontsize=6)
    r_isg = np.corrcoef(a_[j][is_isg], b_[j][is_isg])[0, 1]
    axes[1].axhline(0, c="k", lw=0.4)
    axes[1].axvline(0, c="k", lw=0.4)
    axes[1].set_xlabel("log2FC SARS-CoV-2 vs mock (A549-ACE2)")
    axes[1].set_ylabel("log2FC +ruxolitinib vs SARS-CoV-2")
    axes[1].set_title(f"B  JAK inhibition reverses the ISG response (ISG r = {r_isg:.2f})")
    axes[1].legend(frameon=False, fontsize=6)
    fig.tight_layout()
    save(fig, out, "Fig6_concordance_reversal")
    captions["Fig6_concordance_reversal"] = "A: Infection signatures replicate across cell lines and correlate with the IFN-β control. B: Genes induced by infection are suppressed by ruxolitinib, consistent with a JAK-STAT-dependent ISG program (interventional evidence within the same study)."

    # Fig 7: IFN axis per sample across studies
    fig, axes = plt.subplots(1, 3, figsize=(11, 3.6), gridspec_kw={"width_ratios": [1.6, 1, 1.2]})
    ifn = "HALLMARK_INTERFERON_ALPHA_RESPONSE"
    c, m, _ = raw["GSE147507"]
    groups = [("NHBE", "Series1"), ("Calu3", "Series7"), ("A549-ACE2", "Series16"), ("NHBE", "Series9")]
    pos, ticks, labels = 0, [], []
    for cell, ser in groups:
        mm = m[(m["series"] == ser)]
        if ser == "Series9":
            mm = mm[mm["condition"].isin(["Mock", "IFNB_6h"])]
        sc = mechanism.sample_scores(norm["GSE147507"][mm.index], {ifn: hallmark[ifn]}).loc[ifn]
        for cond, g in mm.groupby("condition", sort=False):
            vals = sc[g.index]
            axes[0].scatter(np.full(len(vals), pos) + np.random.default_rng(1).uniform(-0.12, 0.12, len(vals)), vals,
                            c=cond_color.get(cond, "#333"), s=22, edgecolor="k", linewidth=0.3)
            axes[0].hlines(vals.mean(), pos - 0.3, pos + 0.3, color="k", lw=1)
            ticks.append(pos)
            labels.append(f"{cell}\n{cond.replace('SARS-CoV-2', 'SARS2')}")
            pos += 1
        pos += 0.6
    axes[0].set_xticks(ticks, labels, fontsize=5.5)
    axes[0].set_ylabel("IFN-α module score (mean z)")
    axes[0].set_title("A  Cell lines (within-series z)")
    c, m, _ = raw["GSE152418"]
    sc = mechanism.sample_scores(norm["GSE152418"], {ifn: hallmark[ifn]}).loc[ifn]
    order = ["Healthy", "Moderate", "Severe", "ICU", "Convalescent"]
    data = [sc[m.index[m["severity"] == s]] for s in order]
    axes[1].boxplot(data, widths=0.5, showfliers=False)
    for i, (s, v) in enumerate(zip(order, data), 1):
        axes[1].scatter(np.full(len(v), i) + np.random.default_rng(2).uniform(-0.12, 0.12, len(v)), v, c=sev_color[s], s=16, edgecolor="k", linewidth=0.3)
    axes[1].set_xticks(range(1, 6), order, rotation=30)
    axes[1].set_title("B  PBMC by severity")
    c, m, _ = raw["GSE91061"]
    sc = mechanism.sample_scores(norm["GSE91061"], {"IFNG": hallmark["HALLMARK_INTERFERON_GAMMA_RESPONSE"]}).loc["IFNG"]
    order = [("Pre", "PRCR"), ("On", "PRCR"), ("Pre", "SD"), ("On", "SD"), ("Pre", "PD"), ("On", "PD")]
    data = [sc[m.index[(m["visit"] == v) & (m["response"] == r)]] for v, r in order]
    axes[2].boxplot(data, widths=0.5, showfliers=False)
    for i, ((v, r), x) in enumerate(zip(order, data), 1):
        axes[2].scatter(np.full(len(x), i) + np.random.default_rng(3).uniform(-0.12, 0.12, len(x)), x, c=rc[r], s=14, edgecolor="k", linewidth=0.3)
    axes[2].set_xticks(range(1, 7), [f"{v}\n{r}" for v, r in order])
    axes[2].set_ylabel("IFN-γ module score")
    axes[2].set_title("C  Melanoma by visit and response")
    fig.tight_layout()
    save(fig, out, "Fig7_interferon_axis")
    captions["Fig7_interferon_axis"] = "The IFN axis traced at sample level in all three studies. In cell lines it rises with infection and IFN-β and falls under ruxolitinib. In PBMC it is highest in moderate disease and not raised in ICU patients. In melanoma, on-treatment PR/CR samples score highest. Descriptive; small groups."

    # Fig 8: melanoma paired trajectories
    c, m, _ = raw["GSE91061"]
    x = norm["GSE91061"]
    cyt = x.loc[["GZMA", "PRF1"]].mean()
    ifng = mechanism.sample_scores(x, {"IFNG": hallmark["HALLMARK_INTERFERON_GAMMA_RESPONSE"]}).loc["IFNG"]
    mm = m[~m.duplicated(["patient", "visit"])]
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    for ax, val, name in zip(axes, (cyt, ifng), ("Cytolytic score (mean log2 GZMA, PRF1)", "IFN-γ module score")):
        for i, resp in enumerate(["PRCR", "SD", "PD"]):
            g = mm[mm["response"] == resp]
            deltas = []
            for p, gg in g.groupby("patient"):
                if set(gg["visit"]) == {"Pre", "On"}:
                    pre, on = val[gg.index[gg["visit"] == "Pre"][0]], val[gg.index[gg["visit"] == "On"][0]]
                    ax.plot([i * 2.6, i * 2.6 + 1], [pre, on], c=rc[resp], alpha=0.55, lw=0.8, marker="o", ms=2.5)
                    deltas.append(on - pre)
            if deltas:
                ax.text(i * 2.6 + 0.5, 1.02, f"{resp} n={len(deltas)}\nmedian Δ={np.median(deltas):+.2f}", ha="center", va="bottom", fontsize=6.5, transform=ax.get_xaxis_transform())
        ax.set_xticks([0, 1, 2.6, 3.6, 5.2, 6.2], ["Pre", "On"] * 3)
        ax.set_ylabel(name)
    axes[0].set_title("A  Paired change per patient", pad=22)
    axes[1].set_title("B  Paired IFN-γ program", pad=22)
    fig.tight_layout()
    save(fig, out, "Fig8_melanoma_paired")
    captions["Fig8_melanoma_paired"] = "Within-patient Pre→On changes (one library per patient and visit). The cytolytic score rises in PR/CR and SD patients but barely in PD; the Hallmark IFN-γ module shows no clear paired shift in any group. Descriptive only, small n, no test."

    # Fig 9: engine ORA Reactome (up) for primary contrasts
    prim = ["Calu3_SARS2", "NHBE_IFNB6h", "PBMC_COVID", "Melanoma_OnPre_PRCR"]
    fig, axes = plt.subplots(1, len(prim), figsize=(14, 4.2))
    for ax, cid in zip(axes, prim):
        o = pd.read_csv(mech / f"{cid}.reactome_ora.tsv", sep="\t")
        o = o[(o["direction"] == "up") & (o["pathway_size"] >= 10) & (o["pathway_size"] <= 500)].sort_values("log_pvalue").head(10)
        y = np.arange(len(o))[::-1]
        ratio = o["overlap"] / o["pathway_size"]
        sc = ax.scatter(-o["log_padj"] / np.log(10), y, s=ratio * 400 + 5, c=o["overlap"], cmap="viridis", edgecolor="k", linewidth=0.3)
        ax.set_yticks(y, [p.split(" ", 1)[1][:42] for p in o["pathway"]], fontsize=6)
        ax.set_xlabel("-log10 BH q (engine ORA, up)")
        ax.set_title(LABEL[cid], fontsize=8)
        fig.colorbar(sc, ax=ax, shrink=0.5, label="overlap")
    fig.tight_layout()
    save(fig, out, "Fig9_engine_ORA_reactome")
    captions["Fig9_engine_ORA_reactome"] = "OmicsMechanism engine ORA, unchanged (exact hypergeometric, explicit tested universe, joint BH over all/up/down), on Reactome 98 with up-regulated genes (padj<0.05, |log2FC|≥1). Size = overlap/pathway size. In PBMC the complement and FCGR terms are driven by immunoglobulin transcripts from expanded plasmablasts, not by complement genes themselves. Melanoma terms are weak (few DEGs)."
    (out / "captions.json").write_text(json.dumps(captions, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
