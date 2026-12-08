"""Literature expectations checked against actual outputs (PASS/FAIL).

These checks were written after the first run, so they are a sanity check that the
workflow reproduces published findings, not a pre-registered validation.
"""
import json
import sys
from pathlib import Path

import pandas as pd

CHECKS = [
    # (id, contrast, kind, target, rule, source)
    ("K1", "Calu3_SARS2", "hallmark", "HALLMARK_INTERFERON_ALPHA_RESPONSE", "up", "Blanco-Melo 2020 Fig. 2: ISG induction in Calu-3"),
    ("K2", "A549ACE2_SARS2", "hallmark", "HALLMARK_INTERFERON_ALPHA_RESPONSE", "up", "Blanco-Melo 2020 Fig. 4: ISG induction with ACE2"),
    ("K3", "NHBE_SARS2", "hallmark", "HALLMARK_TNFA_SIGNALING_VIA_NFKB", "up", "Blanco-Melo 2020 Fig. 1: chemokine/NF-kB-dominant NHBE response"),
    ("K4", "NHBE_IFNB6h", "tf_top10", "STAT1,STAT2,IRF9", "all", "Canonical ISGF3 response to IFN-beta (positive control)"),
    ("K5", "A549ACE2_Rux_vs_SARS2", "hallmark", "HALLMARK_INTERFERON_ALPHA_RESPONSE", "down", "Blanco-Melo 2020 Fig. 4: ruxolitinib abolishes ISG response"),
    ("K6", "A549ACE2_Rux_vs_SARS2", "tf", "STAT1", "down", "JAK inhibition reduces STAT1 footprint"),
    ("K7", "PBMC_COVID", "hallmark", "HALLMARK_E2F_TARGETS", "up", "Arunachalam 2020: plasmablast expansion / proliferation"),
    ("K8", "PBMC_COVID", "hallmark", "HALLMARK_INTERFERON_ALPHA_RESPONSE", "up", "Arunachalam 2020 Fig. 2: ISG signature in COVID-19 PBMC"),
    ("K9", "Melanoma_OnPre_PRCR", "hallmark", "HALLMARK_INTERFERON_GAMMA_RESPONSE", "up", "Riaz 2017: immune/IFN-gamma programs up on nivolumab in responders"),
    ("K10", "Melanoma_OnPre_PRCR", "gene", "MLANA", "down", "Riaz 2017: tumor (melanocytic) content falls in responders"),
    ("K11", "Melanoma_OnPre_PD", "n_deg", "0", "max", "Riaz 2017: few on-treatment changes in progressors"),
]


def evaluate(de_dir, mech_dir):
    de_dir, mech_dir = Path(de_dir), Path(mech_dir)
    rows = []
    for cid, contrast, kind, target, rule, src in CHECKS:
        if kind == "hallmark":
            d = pd.read_csv(mech_dir / f"{contrast}.hallmark_gsea.tsv", sep="\t").set_index("pathway").loc[target]
            obs = f"NES={d['nes']:+.2f}, FDR={d['fdr']:.3g}"
            ok = d["fdr"] < 0.05 and (d["nes"] > 0 if rule == "up" else d["nes"] < 0)
        elif kind == "tf":
            d = pd.read_csv(mech_dir / f"{contrast}.tf_collectri.tsv", sep="\t").set_index("source").loc[target]
            obs = f"score={d['score']:+.1f}, padj={d['padj']:.3g}"
            ok = d["padj"] < 0.05 and (d["score"] > 0 if rule == "up" else d["score"] < 0)
        elif kind == "tf_top10":
            d = pd.read_csv(mech_dir / f"{contrast}.tf_collectri.tsv", sep="\t")
            top = list(d.sort_values("score", ascending=False)["source"].head(10))
            want = target.split(",")
            obs = "top10 positive: " + ", ".join(top)
            ok = all(t in top for t in want)
        elif kind == "gene":
            d = pd.read_csv(de_dir / f"{contrast}.de.tsv", sep="\t").set_index("gene_id").loc[target]
            obs = f"log2FC={d['log2fc']:+.2f}, padj={d['padj']:.3g}"
            ok = d["padj"] < 0.05 and (d["log2fc"] > 0 if rule == "up" else d["log2fc"] < 0)
        elif kind == "n_deg":
            d = pd.read_csv(de_dir / f"{contrast}.de.tsv", sep="\t")
            n = int((d["padj"] < 0.05).sum())
            obs = f"DEGs padj<0.05: {n}"
            ok = n <= int(target)
        rows.append(dict(id=cid, contrast=contrast, check=f"{target} {rule}", observed=obs, status="PASS" if ok else "FAIL", source=src))
    return rows


if __name__ == "__main__":
    rows = evaluate(sys.argv[1], sys.argv[2])
    Path(sys.argv[3]).write_text(json.dumps(rows, indent=1))
    for r in rows:
        print(r["id"], r["status"], r["contrast"], r["check"], "|", r["observed"])
