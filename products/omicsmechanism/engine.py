"""Deterministic research-use ORA for a declared human tested universe."""
import argparse
import csv
import hashlib
import io
import json
import math
import platform
import sys
from pathlib import Path

VERSION = "0.2.0"
SIGNED_STATISTICS = {"wald_z", "t", "z"}
# Trusted, project-authored fixture only; canonical JSON asset digest is pinned in code.
APPROVED_SYNTHETIC = {"fixture-v1": "3113fd11467388b0e5367778a81ebcc3bbfa85aec41e6838fb052b60eaea7125"}
FIELDS = ("gene_id", "log2fc", "statistic", "pvalue", "padj")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(value):
    require(isinstance(value, str) and value and value == value.strip(), "invalid identifier")
    return value


def unique_ids(values):
    require(isinstance(values, list) and values, "expected nonempty ID list")
    ids = [identifier(v) for v in values]
    require(len(set(ids)) == len(ids), "duplicate IDs")
    return set(ids)


def finite(value):
    require(not isinstance(value, bool), "boolean is not numeric")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid numeric value") from exc
    require(math.isfinite(number), "nonfinite value")
    return number


def load_genes(raw, metadata):
    require(isinstance(metadata, dict), "metadata must be an object")
    require(metadata.get("species") == "Homo sapiens", "unsupported species")
    require(metadata.get("id_namespace") in {"HGNC_symbol", "Ensembl_gene"}, "unsupported namespace")
    numerator = identifier(metadata.get("numerator"))
    denominator = identifier(metadata.get("denominator"))
    require(numerator != denominator, "contrast groups must differ")
    require(metadata.get("contrast_definition") == "numerator_minus_denominator", "ambiguous contrast")
    require(metadata.get("complete_tested_universe") is True, "complete tested universe required")
    require(metadata.get("statistic_type") in SIGNED_STATISTICS, "explicit signed statistic type required (wald_z, t, z)")
    universe = unique_ids(metadata.get("tested_gene_ids"))
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")), delimiter="\t")
    require(reader.fieldnames == list(FIELDS), "unexpected TSV schema")
    genes = {}
    for row in reader:
        require(None not in row and all(v is not None for v in row.values()), "malformed row")
        gene = identifier(row["gene_id"])
        require(gene not in genes, "duplicate gene")
        numbers = {k: finite(row[k]) for k in FIELDS[1:]}
        require(all(0 <= numbers[k] <= 1 for k in ("pvalue", "padj")), "p-value outside [0,1]")
        effect, statistic = numbers["log2fc"], numbers["statistic"]
        require((effect > 0) == (statistic > 0) and (effect < 0) == (statistic < 0),
                "effect and signed statistic direction mismatch")
        genes[gene] = numbers
    require(set(genes) == universe, "rows differ from declared tested universe")
    return genes


def load_sets(obj, metadata):
    require(isinstance(obj, dict), "gene-set metadata must be an object")
    require(obj.get("data_class") == "synthetic", "only synthetic gene sets authorized in bootstrap")
    require(obj.get("species") == metadata["species"], "gene-set species mismatch")
    require(obj.get("id_namespace") == metadata["id_namespace"], "gene-set namespace mismatch")
    version = identifier(obj.get("version"))
    require(APPROVED_SYNTHETIC.get(version) == sha(canonical(obj).encode("utf-8")),
            "unapproved synthetic asset/version/checksum")
    sets = obj.get("gene_sets")
    require(isinstance(sets, dict) and sets, "missing gene sets")
    return {identifier(name): unique_ids(ids) for name, ids in sets.items()}


def hypergeom_log_tail(N, K, n, k):
    """Natural log P[X >= k]; preserve positive tails below float range."""
    require(all(type(x) is int for x in (N, K, n, k)), "integer counts required")
    require(N > 0 and 0 <= K <= N and 0 <= n <= N and 0 <= k <= min(K, n), "invalid counts")
    lo, hi = max(0, n - (N - K)), min(K, n)
    if k <= lo:
        return 0.0
    if N <= 512:
        numerator = sum(math.comb(K, x) * math.comb(N-K, n-x) for x in range(k, hi+1))
        denominator = math.comb(N, n)
        return math.log(numerator / denominator)
    def logchoose(a, b):
        return math.lgamma(a+1) - math.lgamma(b+1) - math.lgamma(a-b+1)
    first = logchoose(K, k) + logchoose(N-K, n-k) - logchoose(N, n)
    # Accumulate the relative PMF recurrence in log space; no giant integer
    # combinations and no overflow even when starting below the mode.
    relative, total = 0.0, 0.0
    for x in range(k, hi):
        relative += (math.log(K-x) + math.log(n-x)
                     - math.log(x+1) - math.log(N-K-n+x+1))
        high, low = max(total, relative), min(total, relative)
        total = high + math.log1p(math.exp(low-high))
    return min(0.0, first + total)


def hypergeom_tail(N, K, n, k):
    return math.exp(hypergeom_log_tail(N, K, n, k))


def bh_log(log_values):
    """Joint BH adjustment in natural-log space, including extreme tails."""
    m = len(log_values)
    out = [0.0] * m
    running = 0.0
    order = sorted(range(m), key=lambda i: log_values[i])
    for rank in range(m, 0, -1):
        i = order[rank-1]
        running = min(running, log_values[i] + math.log(m/rank))
        out[i] = running
    return out


def bh(values):
    m = len(values)
    out = [1.0] * m
    running = 1.0
    order = sorted(range(m), key=lambda i: values[i])
    for rank in range(m, 0, -1):
        i = order[rank-1]
        running = min(running, values[i] * m / rank)
        out[i] = running
    return out


def ora(genes, sets, alpha=0.05, min_abs_fc=0.0):
    require(math.isfinite(alpha) and 0 < alpha <= 1, "invalid alpha")
    require(math.isfinite(min_abs_fc) and min_abs_fc >= 0, "invalid fold-change threshold")
    universe = set(genes)
    selected = {g for g, v in genes.items() if v["padj"] <= alpha and abs(v["log2fc"]) >= min_abs_fc and v["log2fc"] != 0}
    rows = []
    for direction in ("all", "up", "down"):
        query = {g for g in selected if direction == "all" or (genes[g]["log2fc"] > 0) == (direction == "up")}
        for name, members in sorted(sets.items()):
            mapped = universe & members
            hits = query & mapped
            rows.append(dict(direction=direction, pathway=name, universe_size=len(universe),
                             selected_size=len(query), pathway_size=len(mapped),
                             unmapped_members=len(members-mapped), overlap=len(hits),
                             hit_ids=sorted(hits), log_pvalue=hypergeom_log_tail(len(universe), len(mapped), len(query), len(hits))))
    for row, adjusted in zip(rows, bh_log([r["log_pvalue"] for r in rows])):
        row["log_padj"] = adjusted
        row["pvalue"] = math.exp(row["log_pvalue"])
        row["padj"] = math.exp(adjusted)
        row["pvalue_underflow"] = row["pvalue"] == 0.0
        row["padj_underflow"] = row["padj"] == 0.0
    return rows


def canonical(obj):
    return json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def json_object(raw):
    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, "duplicate JSON key")
            obj[key] = value
        return obj
    return json.loads(raw, object_pairs_hook=no_duplicates)


def run(genes_path, metadata_path, sets_path, output, alpha=0.05, min_abs_fc=0.0):
    raw = {k: Path(p).read_bytes() for k, p in (("genes", genes_path), ("metadata", metadata_path), ("gene_sets", sets_path))}
    meta = json_object(raw["metadata"])
    genes = load_genes(raw["genes"], meta)
    source = json_object(raw["gene_sets"])
    sets = load_sets(source, meta)
    rows = ora(genes, sets, alpha, min_abs_fc)
    result = canonical({"data_class": "synthetic_gene_sets_only", "interpretation": "overrepresentation; not pathway activity or causality", "rows": rows})
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({**row, "hit_ids": json.dumps(row["hit_ids"], separators=(",", ":"))})
    outputs = {"results.json": result.encode(), "results.tsv": buf.getvalue().encode()}
    manifest = {"status": "PASS", "scientific_validation": "NOT_PERFORMED", "engine_version": VERSION,
                "python_version": platform.python_version(), "implementation_sha256": sha(Path(__file__).read_bytes()),
                "parameters": {"alpha": alpha, "min_abs_fc": min_abs_fc, "bh_family": "all directions and pathways"},
                "gene_set_version": source["version"], "gene_set_canonical_sha256": sha(canonical(source).encode("utf-8")),
                "gene_set_authorization": "PINNED_PROJECT_SYNTHETIC_ONLY",
                "statistic_type": meta["statistic_type"], "input_sha256": {k: sha(v) for k,v in raw.items()},
                "output_sha256": {k: sha(v) for k,v in outputs.items()}, "random_seed": None,
                "contrast": {"numerator": meta["numerator"], "denominator": meta["denominator"]}}
    # Exclusive output directory: never overwrite prior evidence.
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    for name, content in outputs.items():
        (out / name).write_bytes(content)
    (out / "manifest.json").write_bytes(canonical(manifest).encode())
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--genes", required=True)
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--gene-sets", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--alpha", type=float, default=0.05)
    parser.add_argument("--min-abs-fc", type=float, default=0.0)
    args = parser.parse_args()
    try:
        run(args.genes, args.metadata, args.gene_sets, args.output, args.alpha, args.min_abs_fc)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        parser.exit(2, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
