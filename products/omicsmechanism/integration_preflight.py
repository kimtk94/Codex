"""Bounded offline synthetic prototypes. No external acquisition or inference authorization."""
import math
from itertools import combinations, product
from input_preflight import sample_preflight, ids, require


def exact_signed(meta, expression, targets):
    """Equal-stratum weighted signed-score sharp-null randomization."""
    require(type(meta) is dict and type(expression) is list, 'invalid input')
    require(type(meta.get('samples')) is list and type(meta.get('genes')) is list, 'invalid dimensions')
    n, g = len(meta['samples']), len(meta['genes'])
    require(4 <= n <= 24 and 1 <= g <= 10000 and n*g <= 240000, 'dimension cap')
    try:
        gate = sample_preflight(meta, expression)
    except (TypeError, KeyError, OverflowError) as exc:
        raise ValueError('malformed input') from exc
    require(gate['allocations'] <= 50000, 'exact allocation cap')
    require(type(targets) is dict and targets and len(targets) <= g, 'invalid targets')
    require(all(k in meta['genes'] and type(v) is int and v in (-1,1) for k,v in targets.items()), 'unmapped or invalid signed target')
    index = {k:i for i,k in enumerate(meta['genes'])}
    scores = [math.fsum(sign*expression[index[k]][j] for k,sign in targets.items())/len(targets) for j in range(n)]
    groups = {}
    for i,s in enumerate(meta['samples']):
        key = s['subject'] if meta['design']=='paired' else s.get('block','all')
        groups.setdefault(key,[]).append(i)
    strata = list(groups.values())
    observed = [tuple(i for i in st if meta['samples'][i]['group']==meta['numerator']) for st in strata]
    def statistic(assignment):
        return math.fsum(math.fsum(scores[i] for i in a)/len(a)-math.fsum(scores[i] for i in st if i not in a)/(len(st)-len(a)) for st,a in zip(strata,assignment))/len(strata)
    effect = statistic(observed)
    tol = 1e-12 * max(abs(s) for s in scores)
    extreme = total = 0
    for a in product(*(combinations(st,len(obs)) for st,obs in zip(strata,observed))):
        total += 1
        extreme += abs(statistic(a)) >= abs(effect)-tol
    require(total == gate['allocations'], 'allocation mismatch')
    return dict(status='SYNTHETIC_ONLY',effect=effect,p_exact=extreme/total,extreme=extreme,allocations=total,scientific_significance_authorized=False)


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
