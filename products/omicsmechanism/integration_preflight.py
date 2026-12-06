"""Bounded offline synthetic prototypes. No external acquisition or inference authorization."""
from input_preflight import ids, require
from stable_prototypes import exact_family


def exact_signed(meta, expression, targets):
    """Single-regulator adapter; exact comparison of represented numeric inputs."""
    result = exact_family(meta, expression, {'single': targets})
    row = result['rows'][0]
    return dict(status='SYNTHETIC_ONLY', effect=row['effect'], p_exact=row['p'],
                extreme=row['extreme'], allocations=result['allocations'],
                scientific_significance_authorized=False)


def matched_contract(host, microbe):
    """Exact subject/timepoint join only; repeated subjects require a different model."""
    def index(rows):
        require(type(rows) is list and 4 <= len(rows) <= 10000, 'invalid sample count')
        require(all(type(r) is dict and set(r)=={'sample','subject','timepoint'} for r in rows), 'invalid sample schema')
        ids([r['sample'] for r in rows]); ids([r['subject'] for r in rows])
        for r in rows:
            ids([r['timepoint']])
        return {(r['subject'],r['timepoint']):r['sample'] for r in rows}
    h,m = index(host),index(microbe)
    require(set(h)==set(m), 'unmatched subjects/timepoints; hypothesis generation only')
    return dict(status='STRUCTURAL_MATCH_ONLY',pairs=[dict(subject=k[0],timepoint=k[1],host=h[k],microbe=m[k]) for k in sorted(h)],association_inference_authorized=False,causal_inference_authorized=False)
