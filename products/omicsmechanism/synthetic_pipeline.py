"""Integrated project-authored synthetic demo; no caller data or network access."""
import argparse
import csv
import io
import json
import platform
from pathlib import Path
import engine
import rank_prototype
import rank_block
import signed_null

VERSION="0.1.0"
SCENARIOS=("base","reversed","ties")
FIXTURE_SETS={"data_class":"synthetic","species":"Homo sapiens","id_namespace":"HGNC_symbol",
              "version":"fixture-v1","gene_sets":{"AB":["A","B"],"CD":["C","D"],"outside":["Z"]}}
REGULONS={"R1":[("A",1),("B",1),("C",-1),("D",-1)],
          "R2":[("A",-1),("B",-1),("C",1),("D",1)],
          "R3":[("E",1),("F",-1)],"unmapped":[("X",1),("Y",-1)]}
PARAMS={"ora_alpha":.05,"ora_min_abs_fc":0.,"rank_min_size":2,"rank_max_size":500,
        "rank_min_coverage":.5,"rank_weight":1,"rank_permutations":999,"legacy_seed":7304,
        "block_seed":7305,"signed_min_size":2,"signed_min_coverage":.5,
        "signed_permutations":999,"signed_seed":7306}

def encoded(obj):
    return engine.canonical(obj).encode("utf-8")

def fixture(scenario):
    engine.require(scenario in SCENARIOS,"unknown synthetic scenario")
    values=[8,6,-7,-5,4,2,-1,-3]
    if scenario=="ties": values[1]=values[0];values[3]=values[2]
    if scenario=="reversed": values=[-x for x in values]
    meta=dict(species="Homo sapiens",id_namespace="HGNC_symbol",
              numerator="synthetic_control" if scenario=="reversed" else "synthetic_treated",
              denominator="synthetic_treated" if scenario=="reversed" else "synthetic_control",
              contrast_definition="numerator_minus_denominator",statistic_type="wald_z",
              complete_tested_universe=True,tested_gene_ids=list("ABCDEFGH"))
    rows=["gene_id\tlog2fc\tstatistic\tpvalue\tpadj"]
    for g,v in zip(meta["tested_gene_ids"],values):
        p,q=(.001,.01) if g in "ABCD" else (.4,.5)
        rows.append(f"{g}\t{v/4}\t{v}\t{p}\t{q}")
    return ("\n".join(rows)+"\n").encode(),meta

def tsv(rows):
    fields=sorted(set().union(*(set(r) for r in rows)))
    buf=io.StringIO(newline="")
    writer=csv.DictWriter(buf,fieldnames=fields,delimiter="\t",lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({k:json.dumps(v,sort_keys=True,allow_nan=False,separators=(",",":"))
                         if isinstance(v,(list,dict)) or v is None or type(v) is bool else v
                         for k,v in row.items()})
    return buf.getvalue().encode()

def run(output,scenario="base"):
    # No external input parameters; source objects originate only from this module.
    raw,meta=fixture(scenario)
    genes=engine.load_genes(raw,meta)
    sets=engine.load_sets(FIXTURE_SETS,meta)
    stats={g:v["statistic"] for g,v in genes.items()}
    p=PARAMS
    ora=engine.ora(genes,sets,p["ora_alpha"],p["ora_min_abs_fc"])
    common=dict(min_size=p["rank_min_size"],max_size=p["rank_max_size"],
                min_coverage=p["rank_min_coverage"],weight=p["rank_weight"],permutations=p["rank_permutations"])
    tied=len(set(stats.values()))!=len(stats)
    legacy={"status":"NOT_TESTED","reason":"tied_ranks","rows":[]} if tied else rank_prototype.prerank(stats,sets,seed=p["legacy_seed"],**common)
    block=rank_block.evaluate(stats,sets,seed=p["block_seed"],**common)
    signed=signed_null.evaluate(stats,REGULONS,min_size=p["signed_min_size"],
                                min_coverage=p["signed_min_coverage"],permutations=p["signed_permutations"],seed=p["signed_seed"])
    results={"data_class":"PROJECT_AUTHORED_SYNTHETIC_ONLY","scenario":scenario,
             "scientific_validation":"NOT_PERFORMED","interpretation":"demonstration only; no causal or clinical claims",
             "ora":{"rows":ora},"legacy_prerank":legacy,"tie_block":block,"signed_regulator":signed}
    outputs={"results.json":encoded(results),"genes.tsv":raw,"metadata.json":encoded(meta),
             "gene_sets.json":encoded(FIXTURE_SETS),"regulons.json":encoded(REGULONS)}
    for method in ("ora","legacy_prerank","tie_block","signed_regulator"):
        if results[method]["rows"]:
            outputs[method+".tsv"]=tsv(results[method]["rows"])
    manifest={"status":"PASS","data_class":results["data_class"],"scientific_validation":"NOT_PERFORMED",
              "pipeline_version":VERSION,"python_version":platform.python_version(),"scenario":scenario,
              "authorization":"BUILT_IN_PROJECT_FIXTURES_ONLY","external_ingestion":False,
              "parameters":p,"contrast":{k:meta[k] for k in ("numerator","denominator","statistic_type")},
              "implementations":{m.__name__:{"version":m.VERSION,"sha256":engine.sha(Path(m.__file__).read_bytes())}
                                 for m in (engine,rank_prototype,rank_block,signed_null)},
              "pipeline_sha256":engine.sha(Path(__file__).read_bytes()),
              "source_policy_sha256":engine.sha(Path(__file__).with_name("source_policy.json").read_bytes()),
              "input_sha256":{k:engine.sha(outputs[k]) for k in ("genes.tsv","metadata.json","gene_sets.json","regulons.json")},
              "output_sha256":{k:engine.sha(v) for k,v in outputs.items()},
              "row_counts":{m:len(results[m]["rows"]) for m in ("ora","legacy_prerank","tie_block","signed_regulator")},
              "method_notes":{"legacy_prerank":"conditional sign nominal p; no ties",
                              "tie_block":"distinct absolute ES statistic, no NES",
                              "signed_regulator":"competitive gene-label null, primary BY",
                              "multiplicity":"separate method families; do not pool or select best p-value"}}
    # Exclusive directory, manifest last: a partial write cannot be a successful run.
    out=Path(output)
    out.mkdir(parents=True,exist_ok=False)
    for name,content in outputs.items():
        with (out/name).open("xb") as f: f.write(content)
    with (out/"manifest.json").open("xb") as f: f.write(encoded(manifest))
    return manifest

def main():
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--scenario",choices=SCENARIOS,default="base")
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    try: run(args.output,args.scenario)
    except (ValueError,OSError,TypeError,KeyError) as exc: parser.exit(2,f"ERROR: {exc}\n")
if __name__=="__main__": main()
