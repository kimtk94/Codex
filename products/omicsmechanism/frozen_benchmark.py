"""Synthetic frozen benchmark adapter; declared lineage only, never scientific approval."""
import hashlib
import json
from benchmark_lineage import screen, null_bounds, need, ident, id_list
from benchmark_metrics import score_case, finite
from paired_benchmark import paired_mrr


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def freeze(spec):
    """Validate score-free roster. Digest must be retained independently before scoring."""
    need(type(spec) is dict and set(spec)=={'data_class','domain','calibration','holdout','roster','universe','methods','primary','baseline'}, 'spec schema')
    need(spec['data_class']=='synthetic' and spec['domain'] in ('bulk','single_cell_pseudobulk'), 'synthetic domain only')
    lineage=screen(spec['calibration'],spec['holdout'])
    need(lineage['status']=='DECLARED_LINEAGE_DISJOINT_ONLY','lineage HOLD')
    need(all(r['domain']==spec['domain'] for r in spec['calibration']+spec['holdout']),'mixed domains')
    universe=id_list(spec['universe']); methods=id_list(spec['methods'])
    need(len(universe)<=1000 and 2<=len(methods)<=10,'family or method cap')
    need(spec['primary'] in methods and spec['baseline'] in methods and spec['primary']!=spec['baseline'],'comparison')
    roster=spec['roster']; need(type(roster) is list and roster,'missing roster')
    holdout={r['case_id']:r for r in spec['holdout']}; seen=set(); roles=set()
    for row in roster:
        need(type(row) is dict and set(row)=={'case_id','role','target','expected_sign'},'roster schema')
        k=row['case_id']; need(ident(k) and k in holdout and k not in seen,'roster identity');seen.add(k)
        role=row['role']; need(role in ('perturbation','null'),'role');roles.add(role)
        if role=='null':need(row['target'] is None and row['expected_sign'] is None,'null target')
        else:need(row['target'] in universe and type(row['expected_sign']) is int and row['expected_sign'] in (-1,1),'target/sign')
    need(seen==set(holdout) and roles=={'perturbation','null'},'incomplete roster or missing role')
    return digest(spec)


def evaluate(spec, expected_sha256, outcomes):
    """Only frozen cases evaluated; absent cases/methods retained as missing, not dropped."""
    need(freeze(spec)==expected_sha256,'frozen digest mismatch')
    need(type(outcomes) is list and len(outcomes)<=len(spec['roster']),'outcome roster size')
    roster={r['case_id']:r for r in spec['roster']}; by_case={r['case_id']:r for r in spec['holdout']}
    methods=spec['methods']; universe=spec['universe']; observed={}
    for row in outcomes:
        need(type(row) is dict and set(row)=={'case_id','by_method'},'outcome schema')
        k=row['case_id']; need(ident(k) and k in roster and k not in observed,'unexpected or duplicate outcome')
        need(type(row['by_method']) is dict and set(row['by_method'])<=set(methods),'unknown method')
        observed[k]=row['by_method']
    positives=[]; nulls={m:[] for m in methods}; missing=[]
    for r in spec['roster']:
        k=r['case_id']; study=by_case[k]['study_group']; scores={}
        for m in methods:
            values=observed.get(k,{}).get(m)
            if values is None:missing.append({'case_id':k,'method':m,'reason':'ABSENT_OR_NULL'})
            if r['role']=='perturbation':
                if values is None:values={}
                need(type(values) is dict,'score type')
                score_case(r['target'],r['expected_sign'],universe,values)
                if not values and observed.get(k,{}).get(m) is not None:missing.append({'case_id':k,'method':m,'reason':'EMPTY_SCORE'})
                scores[m]=values
            else:
                if values is not None:
                    need(type(values) is dict and set(values)==set(universe) and all(finite(v) and 0<=v<=1 for v in values.values()),'incomplete/invalid null q family')
                nulls[m].append(dict(study_group=study,contrast=k,any_significant=None if values is None else any(v<=.05 for v in values.values())))
        if r['role']=='perturbation':positives.append(dict(study=study,contrast=k,target=r['target'],expected_sign=r['expected_sign'],universe=universe,scores_by_method=scores))
    result=paired_mrr(positives,universe,methods,spec['primary'],spec['baseline'],seed=7303,draws=10000)
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',frozen_sha256=expected_sha256,outcomes_sha256=digest(outcomes),domain=spec['domain'],roster_cases=len(roster),observed_cases=len(observed),missing_method_outcomes=missing,paired=result,null_by_method={m:null_bounds(nulls[m]) for m in methods},external_acquisition_authorized=False,scientific_validation_authorized=False)
