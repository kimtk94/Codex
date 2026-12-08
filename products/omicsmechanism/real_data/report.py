"""Self-contained HTML report (figures embedded) for one run directory."""
import argparse
import base64
import html
import json
import platform
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(HERE))
import datasets  # noqa: E402

LIMITS = [
    "Research use only. No clinical, diagnostic or causal claims.",
    "TF and pathway activities are footprint inferences from target-gene expression, not measured activity.",
    "Gene-level statistics (ULM t, gseapy gene-set permutation) ignore inter-gene correlation and are anti-conservative; the project's own audit found the same for its competitive regulator null. Read stars as a ranking.",
    "The literature checks were written after the first run. They show the workflow reproduces published findings; they are not a pre-registered or held-out validation.",
    "CollecTRI and PROGENy were taken from OmniPath with license=academic. Commercial use needs a separate license review (OMA-04).",
    "Melanoma biopsies mix tumor and immune cells, so on-treatment changes partly reflect changes in tumor content.",
    "Only the expression-table tier was executed. The raw FASTQ tier is designed but not run.",
    "Cell-population scores (MCP-counter markers, GPL-3) are relative within a dataset, not cell fractions.",
]


def img(p):
    return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    run = Path(ap.parse_args().run)
    spec = json.loads((HERE / "contrasts.json").read_text())["contrasts"]
    log = json.loads((run / "de" / "de_log.json").read_text())
    ka = json.loads((run / "known_answers.json").read_text())
    caps = json.loads((run / "figures" / "captions.json").read_text())
    refs = json.loads((HERE / "refs_manifest.json").read_text())
    e = html.escape
    rows = "".join(f"<tr><td>{e(c['id'])}</td><td>{e(c['dataset'])}</td><td>{e(c['numerator'])} vs {e(c['denominator'])}</td>"
                   f"<td>{e(str(log[c['id']]['groups']))}</td><td>{e(log[c['id']]['design'])}</td><td>{log[c['id']]['genes_tested']}</td>"
                   f"<td>{log[c['id']]['n_padj05']}</td><td>{e(c['role'])}</td></tr>" for c in spec)
    karows = "".join(f"<tr class='{r['status'].lower()}'><td>{r['id']}</td><td>{e(r['contrast'])}</td><td>{e(r['check'])}</td>"
                     f"<td>{e(r['observed'])}</td><td><b>{r['status']}</b></td><td>{e(r['source'])}</td></tr>" for r in ka)
    extra = run / "deconvolution" / "captions.json"
    if extra.exists():
        for k, v in json.loads(extra.read_text()).items():
            caps[k] = v
    def figpath(k):
        p = run / "figures" / (k + ".png")
        return p if p.exists() else run / "deconvolution" / (k + ".png")
    figs = "".join(f"<figure><img src='{img(figpath(k))}' alt='{e(k)}'><figcaption><b>{e(k)}.</b> {e(v)}</figcaption></figure>"
                   for k, v in caps.items())
    cites = "".join(f"<li><b>{k}</b>: {e(v)}</li>" for k, v in datasets.CITATIONS.items())
    refrows = "".join(f"<tr><td>{e(n)}</td><td>{e(f['license'])}</td><td><code>{f['sha256'][:16]}…</code></td></tr>" for n, f in refs["files"].items())
    pkgs = ", ".join(f"{p} {metadata.version(p)}" for p in ("pydeseq2", "gseapy", "pandas", "numpy", "scipy", "matplotlib"))
    npass = sum(r["status"] == "PASS" for r in ka)
    doc = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>OmicsMechanism real-data run</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:auto;padding:16px;color:#222;line-height:1.45}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 18px}}td,th{{border:1px solid #ddd;padding:4px 6px;text-align:left;vertical-align:top}}
th{{background:#f3f3f3}}tr.pass td:nth-child(5){{color:#1a7f37}}tr.fail td:nth-child(5){{color:#b42318}}
figure{{margin:22px 0;border-top:1px solid #eee;padding-top:10px}}img{{max-width:100%;height:auto}}figcaption{{font-size:13px;color:#444}}
.note{{background:#fff8e1;border:1px solid #f0d58c;padding:8px 12px;border-radius:6px}}code{{font-size:12px}}</style></head><body>
<h1>OmicsMechanism: real public-data run (expression-table tier)</h1>
<p class="note">Research use only. Three published bulk RNA-seq studies, 9 contrasts. Literature checks: <b>{npass}/{len(ka)} PASS</b> (written after the first run; see limitations).</p>
<h2>Studies</h2><ul>{cites}</ul>
<h2>Contrasts</h2><table><tr><th>ID</th><th>GEO</th><th>Contrast</th><th>n</th><th>Design</th><th>Genes tested</th><th>padj&lt;0.05</th><th>Role</th></tr>{rows}</table>
<h2>Literature checks</h2><table><tr><th>ID</th><th>Contrast</th><th>Expectation</th><th>Observed</th><th>Status</th><th>Source</th></tr>{karows}</table>
<h2>Figures</h2>{figs}
<h2>Limitations</h2><ul>{''.join(f'<li>{e(x)}</li>' for x in LIMITS)}</ul>
<h2>Provenance</h2><p>Raw GEO files are verified against SHA256 values pinned in <code>datasets.py</code> before loading. Reference files:</p>
<table><tr><th>File</th><th>License / scope</th><th>SHA256</th></tr>{refrows}</table>
<p>Python {platform.python_version()}; {e(pkgs)}. Methods: PyDESeq2 Wald test (unshrunk log2FC, BH); OmicsMechanism engine.ora on Reactome 98; gseapy prerank (seed 7, 1000 permutations) on the Wald statistic; ULM on CollecTRI (±1 weights) and PROGENy (top 500 genes per pathway).</p>
</body></html>"""
    (run / "report.html").write_text(doc, encoding="utf-8")


if __name__ == "__main__":
    main()
