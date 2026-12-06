"""Synthetic matched host–microbe matrix association; descriptive, not inference."""
import math
from input_preflight import ids, matrix, require
from integration_preflight import matched_contract
from stable_prototypes import relative_zero_clr


def _center_unit(v):
    shift=[x-v[0] for x in v]
    mu=math.fsum(shift)/len(v)
    z=[x-mu for x in shift]
    norm=math.hypot(*z)
    return [x/norm for x in z] if norm else None


def _residual(v,basis):
    z=v[:]
    for _ in range(2):
        for q in basis:
            a=math.fsum(x*y for x,y in zip(z,q))
            z=[x-a*y for x,y in zip(z,q)]
    return z


def _unit(v):
    norm=math.hypot(*v)
    return [x/norm for x in v] if norm>1e-10 else None


def _corr(a,b):
    return None if a is None or b is None else max(-1.,min(1.,math.fsum(x*y for x,y in zip(a,b))))


def matched_association(meta, host, microbe, covariates, delta=.01):
    """Strict one-timepoint-per-subject join; Pearson and partial correlations only.

    Matrices are sample-major with explicit row IDs. Covariates are pre-encoded
    numeric columns, never inferred from outcomes. No p-values or causal claim.
    """
    require(type(meta) is dict and set(meta)=={'data_class','host_scale','microbe_assay','feature_level','functional_evidence'},'metadata schema')
    require(meta['data_class']=='synthetic','synthetic only')
    require(meta['host_scale']=='normalized_log_expression','host scale')
    require((meta['microbe_assay'],meta['feature_level']) in (('16S','ASV'),('shotgun','species')),'assay mismatch')
    require(meta['functional_evidence']=='none','predicted or functional evidence not accepted as measured features')
    def check(obj,limit,counts=False):
        require(type(obj) is dict and set(obj)=={'samples','row_ids','features','values'},'matrix schema')
        require(type(obj['samples']) is list and 6<=len(obj['samples'])<=100,'sample cap')
        require(type(obj['features']) is list and 1<=len(obj['features'])<=limit,'feature cap')
        ids(obj['features']); ids(obj['row_ids'])
        require(all(type(s) is dict and set(s)=={'sample','subject','timepoint'} for s in obj['samples']),'sample schema')
        require(set(obj['row_ids'])==set(s['sample'] for s in obj['samples']),'matrix sample IDs mismatch')
        require(type(obj['values']) is list and len(obj['values'])==len(obj['row_ids']),'matrix row mismatch')
        matrix(obj['values'],len(obj['features']),counts=counts)
        return dict(zip(obj['row_ids'],obj['values']))
    h=check(host,100); m=check(microbe,100,True)
    pairs=matched_contract(host['samples'],microbe['samples'])['pairs']
    n=len(pairs)
    # Strict key matching, no intersection or positional joining.
    require(type(covariates) is dict and set(covariates)=={'subjects','names','values'},'covariate schema')
    subjects=ids(covariates['subjects']); names=covariates['names']
    require(type(names) is list and len(names)<=5,'covariate cap')
    if names: ids(names)
    require(set(subjects)==set(p['subject'] for p in pairs),'covariate subject mismatch')
    require(type(covariates['values']) is list and len(covariates['values'])==n,'covariate row mismatch')
    matrix(covariates['values'],len(names))
    require(n-len(names)-2>=3,'insufficient residual degrees of freedom')
    c=dict(zip(subjects,covariates['values']))
    cov=[c[p['subject']] for p in pairs]
    basis=[]
    for v in zip(*cov):
        u=_center_unit(v); require(u is not None,'constant covariate')
        q=_unit(_residual(u,basis)); require(q is not None,'rank deficient covariates')
        basis.append(q)
    hv=[h[p['host']] for p in pairs]
    mv=[m[p['microbe']] for p in pairs]
    z=relative_zero_clr(microbe['features'],mv,delta)
    def vectors(rows):
        raw=[_center_unit(v) for v in zip(*rows)]
        adjusted=[_unit(_residual(v,basis)) if v is not None else None for v in raw] if basis else raw
        return raw,adjusted
    a,ar=vectors(hv); b,br=vectors(z['clr'])
    out=[]
    for i,g in enumerate(host['features']):
        for j,t in enumerate(z['features']):
            raw=_corr(a[i],b[j]); partial=_corr(ar[i],br[j])
            out.append(dict(host=g,microbe=t,pearson=raw,partial=partial,
                            status='DESCRIPTIVE_ONLY' if partial is not None else 'CONSTANT_OR_EXPLAINED'))
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',pairs=pairs,n=n,covariates=names,
                residual_df=n-len(names)-2,delta=delta,removed_all_zero=z['removed_all_zero'],
                rows=out,association_inference_authorized=False,causal_inference_authorized=False,
                functional_prediction_included=False)
