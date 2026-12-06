"""Synthetic sensitivity evidence gate; never authorizes biological inference."""
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

PIN = '7a4040032e26e554ddffd7933c956d2ce0fc2a9db8fe0fb2363ddd7183781cdc'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def classify(record, *, depth_confounded, alpha):
    require(type(depth_confounded) is bool, 'explicit design flag required')
    require(type(alpha) in (int, float) and 0 < alpha < 1, 'invalid alpha')
    p, effect = record['p'], record['effect']
    require(len(p) == len(effect) == 6, 'six prespecified sensitivity results required')
    require(all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in p), 'invalid p')
    require(all(type(v) in (int, float) and math.isfinite(v) for v in effect), 'invalid effect')
    significant = [v <= alpha for v in p]
    signs = [(v > 0) - (v < 0) for v in effect]
    # Across references this is an estimand sensitivity, not a replication test.
    reference_sensitive = any(significant[i] != significant[i+3] or signs[i] != signs[i+3] for i in range(3))
    pseudocount_sensitive = any(len(set(significant[i:i+3])) > 1 or len(set(signs[i:i+3])) > 1 for i in (0, 3))
    unanimous = all(significant) and len(set(signs)) == 1 and signs[0] != 0
    if depth_confounded:
        status = 'BLOCK_DEPTH_CONFOUNDING'
    elif reference_sensitive or pseudocount_sensitive:
        status = 'SENSITIVE'
    elif unanimous:
        status = 'CONCORDANT_DESCRIPTIVE'
    else:
        status = 'INCONCLUSIVE'
    return dict(status=status, reference_sensitive=reference_sensitive,
                pseudocount_sensitive=pseudocount_sensitive, unanimous=unanimous,
                host_inference='DENY', absolute_abundance_claim='DENY')


def audit(path):
    raw = Path(path).read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN, 'untrusted source digest')
    source = json.loads(raw)
    out = {}
    for name, scenario in source['results'].items():
        # Fixed simulated depths per group; this is not a general confounding detector.
        confounded = scenario['depth'][0] != scenario['depth'][1]
        records = [classify(r, depth_confounded=confounded, alpha=source['alpha']) for r in scenario['records']]
        out[name] = dict(n=len(records), status=dict(sorted(Counter(r['status'] for r in records).items())),
                         naive_unanimous=sum(r['unanimous'] for r in records),
                         reference_sensitive=sum(r['reference_sensitive'] for r in records),
                         pseudocount_sensitive=sum(r['pseudocount_sensitive'] for r in records),
                         host_inference_allowed=sum(r['host_inference'] != 'DENY' for r in records))
    return dict(scope='retrospective synthetic sensitivity classification only', source_sha256=PIN,
                scenarios=out, external_ingestion='DENY', scientific_validation='HOLD',
                limitations=['Retrospective on already inspected simulations; not an independent calibration.',
                             'Across-reference sensitivity compares different estimands; no absolute abundance or causal inference.',
                             'Depth flag uses known simulated design, not an empirical detector; no production integration or validated DA package.'])


if __name__ == '__main__':
    import sys
    print(json.dumps(audit(sys.argv[1]), indent=2, sort_keys=True))
