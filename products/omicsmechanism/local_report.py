"""Generate a local, read-only HTML report from pinned synthetic evidence only."""
import argparse
from pathlib import Path
from html import escape
from collections import Counter
import bundle_verify as v
import synthetic_network as net
from engine import require, canonical

VERSION="0.1.0"
SCENARIOS=("base","reversed","ties")
ROOT=Path(__file__).with_name("evidence")/"demo_bundles"
STYLE="""*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#182431;font:15px/1.5 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:24px}h1,h2,h3{line-height:1.2}h1{font-size:30px;margin:0 0 6px}h2{font-size:24px}h3{font-size:17px}header{border-bottom:1px solid #cad4df;padding:16px 0}nav{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}a{color:#075985}section{background:white;border:1px solid #d8e0e7;border-radius:12px;padding:18px;margin:18px 0}aside{background:#fff3d6;border-left:4px solid #a16207;padding:12px}small,.muted{color:#526476}details{border-top:1px solid #d8e0e7;padding:12px 0}summary{cursor:pointer;font-weight:600}summary:focus-visible,a:focus-visible{outline:3px solid #0369a1;outline-offset:3px}.tablewrap{overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:9px;border-bottom:1px solid #e1e7ed;vertical-align:top}th{background:#edf2f6}code{overflow-wrap:anywhere;font-size:12px}.pill{display:inline-block;border:1px solid #b8c7d4;border-radius:10px;padding:3px 8px;margin:3px 4px 3px 0}.network{min-width:650px;width:100%;height:auto}svg text{font:12px system-ui,sans-serif;fill:#182431}svg .positive{stroke:#117a65}svg .negative{stroke:#a83a46}svg .missing{stroke:#8796a3}svg .discordant{stroke-dasharray:5 4}svg rect{stroke:#8496a7;fill:#f6f9fb}svg .up{fill:#e4f5ed}svg .down{fill:#e6effb}svg .unknown{fill:#eceff2}@media(max-width:600px){main{padding:12px}section{padding:12px}}@media print{body{background:white}nav{display:none}}"""

def e(x):
    if x is None:return "Not tested"
    if isinstance(x,float):return escape(format(x,".6g"))
    if isinstance(x,list):return escape(", ".join(str(i) for i in x) or "—")
    return escape(str(x),quote=True)

def table(headers,rows):
    return '<div class="tablewrap"><table><thead><tr>'+''.join('<th scope="col">'+e(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+e(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'

def details(title,body):
    return '<details><summary>'+e(title)+'</summary>'+body+'</details>'

def network_svg(graph,scenario):
    regulators=[n for n in graph["nodes"] if n["kind"]=="regulator"]
    genes=[n for n in graph["nodes"] if n["kind"]=="gene"]
    width=max(760,76*len(genes))
    coords={}
    for i,n in enumerate(regulators):coords[n["id"]]=((i+.5)*width/len(regulators),50)
    for i,n in enumerate(genes):coords[n["id"]]=((i+.5)*width/len(genes),220)
    prefix="net-"+scenario
    parts=[f'<svg class="network" viewBox="0 0 {width} 270" role="img" aria-label="Synthetic signed graph, all nodes and edges"><defs>',
           f'<marker id="{prefix}-pos" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto"><path d="M0 0 L7 3.5 L0 7 Z" fill="#117a65"/></marker>',
           f'<marker id="{prefix}-neg" markerWidth="6" markerHeight="8" refX="3" refY="4" orient="auto"><path d="M3 0 V8" stroke="#a83a46" stroke-width="2"/></marker></defs>']
    for edge in graph["edges"]:
        x,y=coords[edge["source"]];a,b=coords[edge["target"]]
        cls=("positive" if edge["sign"]==1 else "negative")+(" discordant" if edge["agreement"]=="DISCORDANT" else "")
        if edge["agreement"]=="NOT_EVALUABLE":cls+=" missing"
        marker="pos" if edge["sign"]==1 else "neg"
        parts.append(f'<path class="{cls}" d="M{x:.2f} {y+23} L{a:.2f} {b-23}" stroke-width="1.6" fill="none" marker-end="url(#{prefix}-{marker})"><title>{e(edge["source"])} to {e(edge["target"])}: {e(edge["agreement"])}</title></path>')
    for node in regulators+genes:
        x,y=coords[node["id"]]
        value=node.get("raw_signed_mean") if node["kind"]=="regulator" else node.get("statistic")
        cls="unknown" if value is None else "up" if value>0 else "down" if value<0 else ""
        parts.append(f'<g><rect class="{cls}" x="{x-33:.2f}" y="{y-22}" width="66" height="44" rx="6"/><text x="{x:.2f}" y="{y-4}" text-anchor="middle">{e(node["label"])}</text><text x="{x:.2f}" y="{y+13}" text-anchor="middle">{e(value) if value is not None else "N/A"}</text></g>')
    return '<div class="tablewrap">'+''.join(parts)+'</svg></div>'

def section(root,scenario):
    m,p=v.verify(root/scenario,v.pinned_hash(scenario))
    z=v.parse(p["results.json"])
    graph=net.build(root/scenario,scenario)
    record=v.parse(v.read(Path(__file__).with_name("evidence")/"bundle_network_validation_2026-12-07.json"))
    expected=[r["graph_sha256"] for r in record["scenarios"] if r["name"]==scenario]
    require(len(expected)==1 and v.digest(canonical(graph).encode())==expected[0],"graph digest mismatch")
    r=z["signed_regulator"]["rows"]; b=z["tie_block"]["rows"]; o=z["ora"]["rows"]
    counts=Counter(x["agreement"] for x in graph["edges"])
    body=f'<section id="{scenario}"><h2>{e(scenario.title())}</h2><p class="muted">Contrast: {e(m["contrast"]["numerator"])} minus {e(m["contrast"]["denominator"])}</p>'
    body+='<p>'+''.join(f'<span class="pill">{e(k)}: {e(val)}</span>' for k,val in [("ORA rows",len(o)),("ranked pathways tested",sum(x["status"]=="TESTED" for x in b)),("regulators tested",sum(x["status"]=="TESTED" for x in r)),("regulator BY q ≤ 0.05",sum(x["by_q"] is not None and x["by_q"]<=.05 for x in r))])+'</p>'
    body+='<h3>Regulator hypotheses</h3>'+table(["Regulator","Raw score","Relative direction","Coverage","Two-sided p","BY q","Status"],[(x["regulator"],x["raw_signed_mean"],x["direction"],x["coverage"],x["p_two_sided"],x["by_q"],x["status"]) for x in r])
    body+='<h3>Signed mechanism graph</h3><p>Arrow = positive prior; T-bar = negative prior. Dashed line = discordance. Gray edge = unevaluable. Colors distinguish statistic sign, not proof of activity.</p>'+network_svg(graph,scenario)
    body+='<p>'+e(dict(counts))+'</p><p class="muted">Concordance uses the same input used to infer regulators; it is not independent validation.</p>'
    for reg in sorted(n["id"] for n in graph["nodes"] if n["kind"]=="regulator"):
        edges=[x for x in graph["edges"] if x["source"]==reg]
        body+=details(reg+" — target evidence ("+str(len(edges))+")",table(["Target","Sign","Agreement","Evidence","Version","SHA256","Causal claim"],[(x["target"],x["sign"],x["agreement"],x["evidence_type"],x["source_version"],x["source_sha256"],x["causal_claim"]) for x in edges]))
    body+=details("All gene nodes and input state",table(["Gene","State","Statistic","Log2FC","Adjusted p"],[(n["label"],n["state"],n.get("statistic"),n.get("log2fc"),n.get("padj")) for n in graph["nodes"] if n["kind"]=="gene"]))
    body+=details("Tie-block enrichment — all pathways",table(["Pathway","ES","Absolute ES","Coverage","p","BH q","Leading edge","Status"],[(x["pathway"],x["es"],x["absolute_es"],x["coverage"],x["p_two_sided"],x["bh_q"],x["leading_edge"],x["status"]) for x in b]))
    legacy=z["legacy_prerank"]
    body+=details("Legacy preranked GSEA",'<p>NOT_TESTED: tied ranks</p>' if not legacy["rows"] else table(["Pathway","ES","NES","p","BH q","Status"],[(x["pathway"],x["es"],x["nes"],x["pvalue"],x["bh_q"],x["status"]) for x in legacy["rows"]]))
    body+=details("ORA — all directions",table(["Pathway","Direction","Overlap","Mapped size","Unmapped","p","BH q","Hits"],[(x["pathway"],x["direction"],x["overlap"],x["pathway_size"],x["unmapped_members"],x["pvalue"],x["padj"],x["hit_ids"]) for x in o]))
    body+=details("Provenance and parameters",'<p>Manifest SHA256: <code>'+e(graph["manifest_sha256"])+'</code></p><p>Graph SHA256: <code>'+e(expected[0])+'</code></p>'+table(["Input","SHA256"],sorted(m["input_sha256"].items()))+table(["Parameter","Value"],sorted(m["parameters"].items())))
    return body+'</section>'

def render(root=ROOT):
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>OmicsMechanism AI | Synthetic evidence report</title><style>'+STYLE+'</style></head><body><main><header><h1>OmicsMechanism AI</h1><p>Offline research-use evidence report · '+VERSION+'</p></header><aside><strong>SYNTHETIC DEMO ONLY — SCIENTIFIC VALIDATION NOT PERFORMED</strong><p>No external data, actual biological priors, clinical or causal claims. Competitive gene-label null assumes exchangeable genes. Tie-block ES is distinct from standard GSEA. Separate test families; do not select the smallest p-value across methods.</p></aside><nav aria-label="Scenario navigation">'+''.join(f'<a href="#{s}">{s.title()}</a>' for s in SCENARIOS)+'</nav>'+''.join(section(root,s) for s in SCENARIOS)+'<footer><p>Read-only report. No network, script, upload or deployment functionality.</p></footer></main></body></html>\n').encode("utf-8")

def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    try:
        content=render()
        with Path(args.output).open("xb") as f:f.write(content)
    except (ValueError,OSError,TypeError,KeyError) as exc:parser.exit(2,f"ERROR: {exc}\n")
if __name__=="__main__":main()
