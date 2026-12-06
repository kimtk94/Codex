"""Offline, script-free exploration of previously pinned synthetic evidence."""
import argparse
from pathlib import Path
from collections import Counter
import engine
import bundle_verify as bv
import integrated_demo as demo
import local_report as report
import synthetic_network as net

VERSION="0.1.0"
ROOT=Path(__file__).with_name("evidence")
PIN="970858b0d5923afdc18bce01bbaf6e27d9cacc00a19fc1bd98df2d74aa53b4e6"
EXTRA_STYLE="""
.skip{position:absolute;left:12px;top:-100px;background:white;padding:12px;z-index:2}
.skip:focus{top:8px}main,section,details,.tablewrap{min-width:0}
.tablewrap:focus-visible{outline:3px solid #0369a1;outline-offset:2px}
summary{padding:8px 4px;min-height:44px}
summary:hover{background:#edf2f6}
.network{min-width:0;max-width:100%;height:auto}
small,.muted{color:#435467} .network-panel{border:1px solid #cad4df;border-radius:8px;padding:12px;margin:12px 0}
@media(max-width:600px){h1{font-size:25px}h2{font-size:21px}th,td{padding:7px}nav a{padding:6px}}
"""
def esc(x):return report.e(x)

def graph_panel(graph, scenario):
    nodes={n["id"]:n for n in graph["nodes"]}
    edges=graph["edges"]
    regulators=sorted(n["id"] for n in graph["nodes"] if n["kind"]=="regulator")
    counts=Counter(x["agreement"] for x in edges)
    body='<section id="explore-'+scenario+'"><h3>'+esc(scenario.title())+' scenario</h3>'
    body+='<p>'+esc(len(regulators))+' regulators; '+esc(len(edges))+' edges. '+esc(dict(counts))+'</p>'
    body+='<p>Choose a regulator with the keyboard or pointer. All edges are retained; opening a panel shows its subgraph and evidence table. Shapes indicate prior sign; text identifies agreement. This is synthetic evidence, not measured activity or causality.</p>'
    for j,r in enumerate(regulators):
        selected=[e for e in edges if e["source"]==r]
        sub={"nodes":[nodes[k] for k in sorted({r}|{e["target"] for e in selected})],"edges":selected}
        title=nodes[r]["label"]+" | "+str(len(selected))+" targets | "+nodes[r]["status"]
        body+='<details class="network-panel"><summary>'+esc(title)+'</summary>'
        body+=report.network_svg(sub,scenario+"-r"+str(j))
        body+=report.table(["Target","Prior sign","Agreement","Input state","Statistic","Evidence type","Source version","Source SHA256"],[(nodes[e["target"]]["label"],"positive" if e["sign"]==1 else "negative",e["agreement"],nodes[e["target"]]["state"],nodes[e["target"]].get("statistic"),e["evidence_type"],e["source_version"],e["source_sha256"]) for e in selected])
        body+='</details>'
    body+='<p class="muted">Graph manifest SHA256: <code>'+esc(graph["manifest_sha256"])+'</code></p></section>'
    return body

def render(root=ROOT):
    demo.verify(root/"integrated_demo",PIN)
    pinned=bv.read(root/"integrated_demo/report.html").decode("utf-8")
    legacy=bv.read(root/"integrated_demo/pinned_mrna_report.html")
    record=bv.parse(bv.read(root/"bundle_network_validation_2026-12-07.json"))
    panels=[];counts={}
    for scenario in report.SCENARIOS:
        g=net.build(root/"demo_bundles"/scenario,scenario)
        h=bv.digest(engine.canonical(g).encode())
        expected=[r["graph_sha256"] for r in record["scenarios"] if r["name"]==scenario]
        engine.require(expected==[h],"graph digest mismatch")
        panels.append(graph_panel(g,scenario))
        counts[scenario]={"regulators":sum(n["kind"]=="regulator" for n in g["nodes"]),"edges":len(g["edges"]),"graph_sha256":h}
    explorer='<section id="explorer"><h2>Offline network explorer</h2><aside><strong>LEGACY COMPETITIVE CALIBRATION FAIL</strong><p>These pinned synthetic graphs are independent of the matched host matrix. No p/q values establish scientific significance.</p></aside><nav aria-label="Network scenarios">'+''.join('<a href="#explore-'+s+'">'+s.title()+'</a>' for s in report.SCENARIOS)+'</nav>'+''.join(panels)+'</section>'
    # Fixed markup replacements fail closed if upstream structure changes.
    for old,new in [
        ("</style>",EXTRA_STYLE+"</style>"),
        ("<body><main>","<body><a class=\"skip\" href=\"#v1\">Skip to analysis</a><main>"),
        ('<a href="#evidence">EVIDENCE</a>','<a href="#evidence">EVIDENCE</a><a href="#explorer">NETWORK</a>'),
        ('</main></body>',explorer+'</main></body>')]:
        engine.require(pinned.count(old)==1,"unexpected report markup")
        pinned=pinned.replace(old,new,1)
    # Keyboard-accessible scroll region, explicit name for each evidence table.
    parts=pinned.split('<div class="tablewrap">')
    pinned=parts[0]+''.join('<div class="tablewrap" tabindex="0" role="region" aria-label="Evidence scroll region '+str(i)+'">'+part for i,part in enumerate(parts[1:],1))
    return pinned.encode("utf-8"),legacy,counts

def run(output):
    content,legacy,counts=render()
    root=Path(output);root.mkdir(parents=True,exist_ok=False)
    outputs={"report.html":content,"pinned_mrna_report.html":legacy}
    for name,data in outputs.items():
        with (root/name).open("xb") as f:f.write(data)
    m={"status":"SYNTHETIC_UI_ONLY","version":VERSION,"scientific_validation":"HOLD","external_ingestion":"DENY","legacy_calibration":"FAIL",
       "source_manifest_sha256":PIN,"scenarios":counts,"output_sha256":{k:bv.digest(v) for k,v in outputs.items()},"implementation_sha256":bv.digest(Path(__file__).read_bytes())}
    with (root/"manifest.json").open("xb") as f:f.write(engine.canonical(m).encode())
    return m

def main():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    try:run(a.output)
    except (ValueError,OSError,TypeError,KeyError) as exc:p.exit(2,"ERROR: "+str(exc)+"\n")
if __name__=="__main__":main()
