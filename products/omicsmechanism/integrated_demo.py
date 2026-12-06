"""Built-in synthetic multi-omics demo; no external input, network or scientific authorization."""
import argparse
import hashlib
import platform
from pathlib import Path
import engine
import synthetic_pipeline as mrna
import local_report as html
import bundle_verify as bv
import stable_prototypes as signed
import input_preflight as qc
import microbiome_randomization as beta
import microbiome_reference_da as da
import matched_matrix as matched

VERSION="0.2.0"
FILES={"inputs.json","results.json","report.html","pinned_mrna_report.html"}
MODULES=(engine,mrna,html,bv,signed,qc,beta,da,matched)
def enc(obj):
    return engine.canonical(obj).encode("utf-8")
def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def fixture():
    subjects=[str(i) for i in range(8)]
    group=["A"]*4+["B"]*4
    c=[-1,-1,1,1,-1,-1,1,1]
    h=[[3*c[i]+(i%2)*2,(-1)**i,5] for i in range(8)]
    counts=[[16,64 if group[i]=="A" else 16,16+i,0] for i in range(8)]
    features=["ref","target","stable","absent"]
    samples=[dict(id="m"+s,subject=s,group=g) for s,g in zip(subjects,group)]
    bm=dict(data_class="synthetic",assay="16S",feature_level="ASV",features=features,samples=samples,design="independent",assignment="randomized",numerator="A",denominator="B")
    dm=dict(bm,reference="ref",tested_features=["target","stable"])
    qm=dict(data_class="synthetic",assay="16S",feature_level="ASV",features=features,samples=[s["id"] for s in samples])
    hm=dict(data_class="synthetic",species="Homo sapiens",namespace="HGNC_symbol",scale="normalized_log_expression",genes=["G1","G2","G3"],samples=[dict(id="h"+s,subject=s,group=g) for s,g in zip(subjects,group)],design="independent",assignment="randomized",numerator="A",denominator="B")
    def obj(prefix,features,values):
        return dict(samples=[dict(sample=prefix+s,subject=s,timepoint="T0") for s in subjects],row_ids=[prefix+s for s in subjects],features=features,values=values)
    mm=dict(data_class="synthetic",host_scale="normalized_log_expression",microbe_assay="16S",feature_level="ASV",functional_evidence="none")
    return dict(sample_meta=hm,host_expression=[list(v) for v in zip(*h)],regulons={"R_demo":{"G1":1,"G2":-1}},microbiome_meta=bm,da_meta=dm,qc_meta=qm,counts=counts,match_meta=mm,host=obj("h",hm["genes"],h),microbe=obj("m",features,counts),covariates=dict(subjects=subjects,names=["c"],values=[[v] for v in c]),delta=.01,
                provenance="Matched host and microbe fixture shares subjects. V1 legacy DEG fixture is independent and not derived from this host matrix.")

def render(z, inputs, input_sha):
    t=html.table
    r=z["v1"]["ora"]["rows"]; s=z["v2"]["sample_level"]["rows"]
    b=z["v3"]["beta"]; a=z["v3"]["qc"]["alpha"]; d=z["v3"]["reference_da"]; m=z["v4"]
    def section(id,title,body):return '<section id="'+id+'"><h2>'+title+'</h2>'+body+'</section>'
    body=section("v1","V1 | mRNA interpretation",'<p>Separate built-in DEG fixture. Not derived from matched host expression. Full ranked and signed results in results.json.</p>'+t(["Pathway","Direction","Overlap","p","BH q"],[(x["pathway"],x["direction"],x["overlap"],x["pvalue"],x["padj"]) for x in r]))
    body+=section("v2","V2 | Mechanism hypotheses",'<p>Legacy competitive gene-label calibration FAILED under correlated null. Its p/q values are not scientific evidence. Sample-level exact result below uses a distinct null and independent synthetic fixture. <a href="pinned_mrna_report.html">Open previous pinned network demo (legacy; calibration failed)</a>.</p>'+t(["Regulator","Effect","Exact p","BH","BY"],[(x["regulator"],x["effect"],x["p"],x["bh"],x["by"]) for x in s]))
    body+=section("v3","V3 | Microbiome",'<p>Relative CLR geometry; zero replacement sensitivity; dispersion is a joint-null contrast, not pure PERMDISP. DA uses fixed positive reference; not absolute abundance.</p>'+t(["Sample","Depth","Observed","Shannon"],[(x["sample"],x["depth"],x["observed"],x["shannon"]) for x in a])+t(["Partial R2","Pseudo F","Exact p","Allocations","Dispersion status","Dispersion p"],[(b["partial_r2"],b["pseudo_f"],b["p_exact"],b["allocations"],b["dispersion"]["status"],b["dispersion"]["p_exact"])])+t(["Taxon","Reference","Log2 ratio effect","Exact p","BH","BY"],[(x["feature"],x["reference"],x["effect_log2_ratio"],x["p_exact"],x["bh"],x["by"]) for x in d["rows"]])+'<p>All-zero features removed from CLR: '+html.e(b["removed_all_zero"])+'; untested DA features: '+html.e(d["untested_features"])+'</p>')
    body+=section("v4","V4 | Matched integration",'<p>One timepoint per subject. Partial correlations are descriptive, not causal or inferential. Predicted functional evidence excluded.</p>'+t(["Subject","Timepoint","Host","Microbe"],[(x["subject"],x["timepoint"],x["host"],x["microbe"]) for x in m["pairs"]])+t(["Host","Microbe","Pearson","Partial","Status"],[(x["host"],x["microbe"],x["pearson"],x["partial"],x["status"]) for x in m["rows"]]))
    body+=section("evidence","Evidence and limits",'<p>Input SHA256: <code>'+input_sha+'</code></p>'+t(["Gate","Status"],sorted(z["gates"].items()))+'<p>Output hashes and implementation hashes are in manifest.json. No external upload, biological validation, clinical use or deployment.</p>')
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'"><title>OmicsMechanism | Synthetic multi-omics</title><style>'+html.STYLE+'</style></head><body><main><header><h1>OmicsMechanism AI</h1><p>Offline multi-omics demo '+VERSION+'</p></header><aside><strong>SYNTHETIC ONLY | SCIENTIFIC VALIDATION HOLD</strong><p>All outputs are demonstrations. No causal, clinical or absolute abundance claims.</p></aside><nav aria-label="Report sections">'+''.join('<a href="#'+i+'">'+i.upper()+'</a>' for i in ("v1","v2","v3","v4","evidence"))+'</nav>'+body+'</main></body></html>\n').encode("utf-8")

def run(output):
    root=Path(output);root.mkdir(parents=True,exist_ok=False)
    # Nested legacy run deliberately has its own independent input provenance.
    legacy=mrna.run(root/"mrna")
    r=bv.parse((root/"mrna/results.json").read_bytes())
    i=fixture()
    z=dict(data_class="PROJECT_AUTHORED_SYNTHETIC_ONLY",scientific_validation="HOLD",
           v1={"ora":r["ora"],"legacy_prerank":r["legacy_prerank"],"tie_block":r["tie_block"],"fixture_relationship":"INDEPENDENT_DEG_FIXTURE"},
           v2={"legacy_competitive":r["signed_regulator"],"legacy_calibration":"FAIL","sample_level":signed.exact_family(i["sample_meta"],i["host_expression"],i["regulons"])},
           v3={"qc":qc.microbiome_qc(i["qc_meta"],i["counts"]),"beta":beta.clr_randomization(i["microbiome_meta"],i["counts"],i["delta"]),"reference_da":da.reference_da(i["da_meta"],i["counts"])},
           v4=matched.matched_association(i["match_meta"],i["host"],i["microbe"],i["covariates"],i["delta"]),
           gates={"external_ingestion":"DENY","scientific_validation":"HOLD","legacy_competitive_calibration":"FAIL","business_validation":"HOLD","deployment":"NOT_PERFORMED","data":"BUILT_IN_SYNTHETIC_ONLY"})
    raw=enc(i)
    # Add explicit calibration warning inside the separate legacy report.
    old=html.render().replace(b'<body><main>',b'<body><main><aside><strong>SCIENTIFIC CALIBRATION FAIL: legacy competitive regulator test under correlated null. No biological significance.</strong></aside>',1)
    outputs={"inputs.json":raw,"results.json":enc(z),"report.html":render(z,i,sha(raw)),"pinned_mrna_report.html":old}
    for name,raw in outputs.items():
        with (root/name).open("xb") as f:f.write(raw)
    hashes={p.relative_to(root).as_posix():sha(p.read_bytes()) for p in sorted(root.rglob("*")) if p.is_file()}
    m=dict(status="TECHNICAL_PASS_ONLY",version=VERSION,python=platform.python_version(),data_class=z["data_class"],gates=z["gates"],
           input_sha256={"inputs.json":hashes["inputs.json"],**{"mrna/"+k:v for k,v in legacy["input_sha256"].items()}},
           output_sha256=hashes,implementations={x.__name__:sha(Path(x.__file__).read_bytes()) for x in MODULES},
           workflow_sha256=sha(Path(__file__).read_bytes()),source_policy_sha256=sha(Path(__file__).with_name("source_policy.json").read_bytes()))
    with (root/"manifest.json").open("xb") as f:f.write(enc(m))
    return m

def verify(root,expected):
    root=Path(root)
    engine.require(root.is_dir() and not root.is_symlink(),"invalid directory")
    raw=bv.read(root/"manifest.json")
    engine.require(sha(raw)==expected,"manifest mismatch")
    m=bv.parse(raw)
    engine.require(m["status"]=="TECHNICAL_PASS_ONLY" and m["gates"]["external_ingestion"]=="DENY" and m["gates"]["scientific_validation"]=="HOLD","invalid gate")
    nested={"mrna/"+p for p in ("manifest.json","results.json","genes.tsv","metadata.json","gene_sets.json","regulons.json","ora.tsv","legacy_prerank.tsv","tie_block.tsv","signed_regulator.tsv")}
    allowed=FILES|nested
    paths=list(root.rglob("*"))
    engine.require(all(not p.is_symlink() for p in paths),"symlink")
    engine.require({p.relative_to(root).as_posix() for p in paths if p.is_dir()}=={"mrna"},"unexpected directory")
    engine.require(set(m["output_sha256"])==allowed and {p.relative_to(root).as_posix() for p in paths if p.is_file()}==allowed|{"manifest.json"},"unexpected files")
    for name in allowed:
        engine.require(sha(bv.read(root/name))==m["output_sha256"][name],"digest mismatch: "+name)
    for name,digest in m["input_sha256"].items():
        engine.require(name in allowed and m["output_sha256"][name]==digest,"input digest mismatch")
    return m

def main():
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    try:run(a.output)
    except (ValueError,OSError,TypeError,KeyError) as exc:p.exit(2,"ERROR: "+str(exc)+"\n")
if __name__=="__main__":main()
