"""Offline synthetic preflight prototype. NOT an ingestion authorization boundary."""
import csv
import hashlib
import io
import json
import math
import re

FIELDS = ('gene_id', 'log2fc', 'statistic', 'pvalue', 'padj')
ENSEMBL = re.compile(r'ENSG[0-9]{11}\Z')
MAX_BYTES = 8_000_000
MAX_GENES = 100_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key')
        result[key] = value
    return result


def preflight(raw, universe_raw, expected_universe_sha256, metadata):
    """Test a narrow unshrunk two-sided Wald z / full-family BH contract.

    The expected digest must be supplied independently in a future approved
    integration. Digest agreement cannot establish upstream scientific validity.
    No gene normalization, mapping, external data retrieval or CLI integration.
    """
    require(isinstance(metadata, dict), 'metadata object required')
    require(metadata.get('data_class') == 'synthetic', 'synthetic prototype only')
    require(metadata.get('species') == 'Homo sapiens', 'unsupported species')
    require(metadata.get('id_namespace') == 'Ensembl_gene_unversioned', 'unsupported namespace')
    require(metadata.get('statistic_type') == 'wald_z' and metadata.get('pvalue_method') == 'two_sided_normal', 'unsupported statistic contract')
    require(metadata.get('effect_type') == 'unshrunk' and metadata.get('adjustment') == 'BH_all_tested', 'unsupported effect or adjustment')
    require(metadata.get('contrast_definition') == 'numerator_minus_denominator', 'contrast definition required')
    a, b = metadata.get('numerator'), metadata.get('denominator')
    require(all(isinstance(x, str) and x and x == x.strip() for x in (a, b)) and a != b, 'invalid contrast')
    require(type(raw) is bytes and type(universe_raw) is bytes and 0 < len(raw) <= MAX_BYTES and 0 < len(universe_raw) <= MAX_BYTES, 'input byte limit')
    require(digest(universe_raw) == expected_universe_sha256, 'universe digest mismatch')
    manifest = json.loads(universe_raw, object_pairs_hook=unique_object)
    require(isinstance(manifest, dict) and manifest.get('data_class') == 'synthetic', 'synthetic manifest required')
    release = manifest.get('namespace_release')
    require(isinstance(release, str) and release and release == metadata.get('namespace_release'), 'namespace release mismatch')
    ids = manifest.get('tested_gene_ids')
    require(isinstance(ids, list) and 0 < len(ids) <= MAX_GENES, 'universe size limit')
    require(all(isinstance(g, str) and ENSEMBL.fullmatch(g) for g in ids), 'invalid universe ID')
    require(len(set(ids)) == len(ids), 'duplicate universe ID')
    universe = set(ids)
    reader = csv.DictReader(io.StringIO(raw.decode('utf-8')), delimiter='\t')
    require(reader.fieldnames == list(FIELDS), 'unexpected TSV schema')
    rows = {}
    for row in reader:
        require(None not in row and all(v is not None for v in row.values()), 'malformed row')
        gene = row['gene_id']
        require(gene in universe and gene not in rows, 'unexpected or duplicate gene')
        e, z, p, q = (float(row[k]) for k in FIELDS[1:])
        require(all(math.isfinite(x) for x in (e, z, p, q)), 'nonfinite number')
        require((e > 0, e < 0) == (z > 0, z < 0), 'direction mismatch')
        require(0 < p <= 1 and 0 < q <= 1, 'zero or invalid p/q; log-tail adapter required')
        expected = math.erfc(abs(z) / math.sqrt(2))
        require(expected >= 1e-300 and math.isclose(p, expected, rel_tol=1e-7, abs_tol=0), 'p-value mismatch or unsupported extreme tail')
        rows[gene] = (p, q)
    require(set(rows) == universe, 'incomplete tested universe')
    running = 1.0
    ranked = sorted(rows, key=lambda g: (rows[g][0], g))
    m = len(ranked)
    for i in range(m-1, -1, -1):
        p, q = rows[ranked[i]]
        running = min(running, p*m/(i+1))
        require(math.isclose(q, running, rel_tol=1e-7, abs_tol=0), 'BH full-family mismatch')
    return {'status': 'SYNTHETIC_CONTRACT_PASS', 'n_genes': m,
            'universe_sha256': digest(universe_raw), 'input_sha256': digest(raw),
            'upstream_completeness': 'NOT_AUTHENTICATED', 'authorization': 'NOT_AUTHORIZED'}
