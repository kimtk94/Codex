"""Run all declared contrasts; writes DE tables (symbol space) + normalized matrices."""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import datasets, de, idmap  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--hgnc", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args()
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=False)
    spec = json.loads((HERE / "contrasts.json").read_text())
    hgnc = idmap.load_hgnc(a.hgnc)
    cache, log = {}, {}
    for c in spec["contrasts"]:
        if c["dataset"] not in cache:
            cache[c["dataset"]] = datasets.LOADERS[c["dataset"]](a.data)
        counts, meta, ns = cache[c["dataset"]]
        res, norm, m, info = de.run_deseq(counts, meta, c)
        sym, mapinfo = idmap.to_symbols(res, hgnc, ns)
        sym.to_csv(out / f"{c['id']}.de.tsv", sep="\t", index=False)
        norm.to_csv(out / f"{c['id']}.lognorm.tsv.gz", sep="\t", float_format="%.4f")
        m.to_csv(out / f"{c['id']}.samples.tsv", sep="\t")
        info.update(mapping=mapinfo, n_padj05=int((sym["padj"] < 0.05).sum()))
        log[c["id"]] = info
        print(c["id"], info["groups"], info["genes_tested"], "padj<.05:", info["n_padj05"], flush=True)
    (out / "de_log.json").write_text(json.dumps(log, indent=1))


if __name__ == "__main__":
    main()
