"""Pure offline format adapters. Synthetic tests only; no external ingestion authorization.

An adapter output is NOT a licensed asset. A separately reviewed raw-to-canonical
manifest and source_gate authorization are required before analysis.
"""
import hashlib
import json
import re
from collections import Counter, defaultdict

VERSION = "0.1.0"
ENSG = re.compile(r"ENSG[0-9]{11}")
REACTOME = re.compile(r"R-HSA-[0-9]+")
GO = re.compile(r"GO:[0-9]{7}")


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def finish(raw, source, version, sets, counts, labels, extra):
    require(isinstance(version, str) and version.strip() == version and version, "version required")
    require(bool(sets), "no eligible gene sets")
    payload = {"source": source, "version": version, "species": "Homo sapiens",
               "id_namespace": "Ensembl_gene", "gene_sets": {
                   k: sorted(v) for k,v in sorted(sets.items())},
               "labels": dict(sorted(labels.items())),
               "authorization": "NOT_AUTHORIZED"}
    encoded = canonical(payload)
    return payload, {"adapter_version": VERSION, "raw_sha256": sha(raw),
                     "canonical_sha256": sha(encoded), "counts": dict(sorted(counts.items())),
                     "gene_sets": len(sets), "unique_members": len(set().union(*sets.values())),
                     **extra}


def reactome(raw, version):
    """Six-column Ensembl-to-pathway mapping; retain exact human gene IDs only."""
    sets, labels, counts = defaultdict(set), {}, Counter()
    for line in raw.decode("utf-8").splitlines():
        if not line:
            continue
        counts["rows"] += 1
        fields = line.split("\t")
        require(len(fields) == 6, "Reactome expected six fields")
        gene, pathway, url, label, evidence, species = fields
        require(all(fields), "empty Reactome field")
        if species != "Homo sapiens":
            counts["nonhuman"] += 1
            continue
        if not ENSG.fullmatch(gene):
            counts["non_gene_or_versioned_id"] += 1
            continue
        require(REACTOME.fullmatch(pathway), "invalid human pathway ID")
        require(pathway not in labels or labels[pathway] == label, "conflicting pathway label")
        labels[pathway] = label
        counts["eligible_rows"] += 1
        if gene in sets[pathway]:
            counts["duplicate_membership"] += 1
        sets[pathway].add(gene)
    require(counts["rows"] == counts["nonhuman"] + counts["non_gene_or_versioned_id"] +
            counts["eligible_rows"], "row accounting mismatch")
    return finish(raw, "Reactome", version, sets, counts, labels,
                  {"scope": "human Ensembl gene exact IDs; no version stripping; memberships only"})


def go_gaf(raw, version, protein_to_gene):
    """Uncompressed GAF 2.2 bytes; direct positive annotations only.

    Caller supplies explicit UniProtKB accession -> list of Ensembl gene IDs.
    Ambiguous or missing mappings are counted, not guessed. No ancestor propagation,
    gene symbols, annotation extensions or interaction-taxon inference.
    """
    require(isinstance(protein_to_gene, dict), "mapping object required")
    for key, values in protein_to_gene.items():
        require(isinstance(key,str) and key and isinstance(values,list)
                and all(isinstance(x,str) and ENSG.fullmatch(x) for x in values)
                and len(values)==len(set(values)), "invalid mapping entry")
    sets, counts = defaultdict(set), Counter()
    header = False
    for line in raw.decode("utf-8").splitlines():
        if not line:
            continue
        if line.startswith("!"):
            if line == "!gaf-version: 2.2":
                header = True
            continue
        require(header, "GAF 2.2 header required before rows")
        counts["rows"] += 1
        f = line.split("\t")
        require(len(f)==17, "GAF expected 17 fields")
        require(f[0] and f[1] and f[3] and GO.fullmatch(f[4]) and f[5] and f[6]
                and f[8] in {"F","P","C"} and f[12], "invalid required GAF field")
        if f[12].split("|")[0] != "taxon:9606":
            counts["nonhuman"] += 1
            continue
        if "NOT" in f[3].split("|"):
            counts["negated"] += 1
            continue
        if f[0] != "UniProtKB" or f[16] or "|" in f[12] or f[15]:
            counts["unsupported_context_or_namespace"] += 1
            continue
        genes = protein_to_gene.get(f[1], [])
        if len(genes) != 1:
            counts["unmapped" if not genes else "ambiguous"] += 1
            continue
        counts["eligible_rows"] += 1
        if genes[0] in sets[f[4]]:
            counts["duplicate_membership"] += 1
        sets[f[4]].add(genes[0])
    require(header, "missing GAF header")
    require(counts["rows"] == sum(counts[k] for k in (
        "nonhuman","negated","unsupported_context_or_namespace","unmapped","ambiguous","eligible_rows")),
        "row accounting mismatch")
    mapping_bytes = canonical({k: sorted(v) for k,v in protein_to_gene.items()})
    return finish(raw, "GO", version, sets, counts, {}, {
        "mapping_sha256": sha(mapping_bytes),
        "scope": "direct positive human protein annotations; no ontology propagation; GAF decompressed bytes only",
        "mapping_authorization": "NOT_AUTHORIZED"})
