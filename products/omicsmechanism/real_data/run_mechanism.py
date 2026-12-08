"""Run engine ORA, preranked GSEA (Hallmark, Reactome), TF (CollecTRI) and PROGENy on every DE table."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import idmap, mechanism  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--de", required=True)
    ap.add_argument("--refs", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--permutations", type=int, default=1000)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    approved = set(idmap.load_hgnc(Path(a.refs) / "hgnc_complete_set.txt")["symbol"])
    reactome = mechanism.load_reactome(a.refs)
    hallmark = mechanism.load_hallmark(a.refs)
    collectri = mechanism.load_collectri(a.refs, approved)
    progeny = mechanism.load_progeny(a.refs, approved)
    summary = {}
    for c in json.loads((HERE / "contrasts.json").read_text())["contrasts"]:
        cid = c["id"]
        de = pd.read_csv(Path(a.de) / f"{cid}.de.tsv", sep="\t")
        stat = de.set_index("gene_id")["statistic"]
        ora = mechanism.engine_ora(de, reactome)
        ora.to_csv(out / f"{cid}.reactome_ora.tsv", sep="\t", index=False)
        hm = mechanism.prerank(de, hallmark, permutations=a.permutations)
        hm.to_csv(out / f"{cid}.hallmark_gsea.tsv", sep="\t", index=False)
        rg = mechanism.prerank(de, reactome, permutations=a.permutations)
        rg.to_csv(out / f"{cid}.reactome_gsea.tsv", sep="\t", index=False)
        tf = mechanism.ulm(stat, collectri)
        tf.to_csv(out / f"{cid}.tf_collectri.tsv", sep="\t", index=False)
        pg = mechanism.ulm(stat, progeny)
        pg.to_csv(out / f"{cid}.progeny.tsv", sep="\t", index=False)
        summary[cid] = dict(
            ora_sig=int((ora["padj"] < 0.05).sum()),
            hallmark_top=hm.head(5)[["pathway", "nes", "fdr"]].to_dict("records"),
            tf_top=tf.head(8)[["source", "score", "padj"]].to_dict("records"),
            progeny=pg.sort_values("score", ascending=False)[["source", "score", "padj"]].to_dict("records"))
        print(cid, "ORA sig:", summary[cid]["ora_sig"], "| TF:", ", ".join(f"{r['source']}{r['score']:+.1f}" for r in summary[cid]["tf_top"][:6]), flush=True)
    (out / "mechanism_summary.json").write_text(json.dumps(summary, indent=1, default=float))


if __name__ == "__main__":
    main()
