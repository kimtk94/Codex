"""Evidence-separated signed graph from a verified pinned synthetic bundle."""
import bundle_verify as v
from engine import load_genes,require
VERSION="0.1.0"

def build(directory,scenario):
    pinned=v.pinned_hash(scenario)
    m,p=v.verify(directory,pinned)
    require(m["scenario"]==scenario,"scenario mismatch")
    meta=v.parse(p["metadata.json"])
    genes=load_genes(p["genes.tsv"],meta)
    prior=v.parse(p["regulons.json"])
    result=v.parse(p["results.json"])
    scores={r["regulator"]:r for r in result["signed_regulator"]["rows"]}
    require(set(prior)==set(scores),"regulator identity mismatch")
    nodes=[];edges=[]
    for g,d in sorted(genes.items()):
        nodes.append(dict(id="gene:"+g,label=g,kind="gene",state="SYNTHETIC_INPUT",
                          statistic=d["statistic"],log2fc=d["log2fc"],padj=d["padj"]))
    for reg,targets in sorted(prior.items()):
        r=scores[reg];d=r["direction"]
        nodes.append(dict(id="regulator:"+reg,label=reg,kind="regulator",state="SYNTHETIC_INFERENCE",
                          direction=d,by_q=r["by_q"],status=r["status"],raw_signed_mean=r["raw_signed_mean"]))
        for gene,sign in sorted(targets):
            observed=genes.get(gene)
            if observed is None and not any(n["id"]=="gene:"+gene for n in nodes):
                nodes.append(dict(id="gene:"+gene,label=gene,kind="gene",state="NOT_IN_TESTED_UNIVERSE"))
            agreement="NOT_EVALUABLE"
            if observed is not None and observed["statistic"]!=0 and d in ("positive","negative") and r["status"]=="TESTED":
                predicted=(1 if d=="positive" else -1)*sign
                agreement="CONCORDANT" if predicted*observed["statistic"]>0 else "DISCORDANT"
            edges.append(dict(source="regulator:"+reg,target="gene:"+gene,sign=sign,
                              relation="SYNTHETIC_SIGNED_PRIOR",evidence_type="PROJECT_AUTHORED_FIXTURE",
                              source_version="synthetic_pipeline_v"+m["pipeline_version"],source_sha256=m["input_sha256"]["regulons.json"],
                              species_context="synthetic_human_like",tissue_context="NOT_APPLICABLE",
                              literature_refs=[],license_status="PROJECT_AUTHORED_SYNTHETIC",
                              agreement=agreement,causal_claim=False))
    return dict(version=VERSION,data_class=m["data_class"],scenario=scenario,scientific_validation="NOT_PERFORMED",
                manifest_sha256=pinned,interpretation="synthetic evidence graph only; concordance is not independent validation or causality",
                nodes=sorted(nodes,key=lambda x:x["id"]),edges=edges)
