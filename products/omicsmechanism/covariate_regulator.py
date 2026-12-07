"""Synthetic complete randomized two-arm regulator score; fixed pre-treatment covariate."""
import itertools
import math
import numpy as np


def evaluate(expression, genes, targets, treated, covariate, *, perturbed_gene, regulator, data_class):
    if data_class != 'synthetic': raise ValueError('synthetic only')
    if not isinstance(genes,list) or len(set(genes))!=len(genes) or not all(isinstance(g,str) and g and g.strip()==g for g in genes): raise ValueError('gene IDs')
    x=np.asarray(expression,dtype=float); c=np.asarray(covariate,dtype=float)
    if x.ndim!=2 or x.shape[0]!=len(genes) or not np.isfinite(x).all(): raise ValueError('expression')
    n=x.shape[1]
    if not 6<=n<=16 or c.shape!=(n,) or not np.isfinite(c).all(): raise ValueError('design')
    if not isinstance(treated,list) or len(treated)<2 or n-len(treated)<2 or len(set(treated))!=len(treated) or not all(type(i) is int and 0<=i<n for i in treated): raise ValueError('assignment')
    if not isinstance(targets,dict) or not targets or not all(g in genes and type(s) is int and s in (-1,1) for g,s in targets.items()): raise ValueError('targets')
    if not all(isinstance(g,str) and g and g.strip()==g for g in (perturbed_gene,regulator)): raise ValueError('explicit exclusion IDs')
    excluded=sorted(set(targets)&{regulator,perturbed_gene}); eligible=sorted(set(targets)-set(excluded))
    if len(eligible)<2: raise ValueError('insufficient eligible targets')
    z=c-c.mean(); norm=np.linalg.norm(z)
    if norm<=1e-10: raise ValueError('constant covariate')
    z=z/norm
    score=np.mean([targets[g]*x[genes.index(g)] for g in eligible],axis=0)
    centered=score-score.mean(); residual=centered-z*np.dot(z,centered)
    if np.linalg.norm(residual)<=1e-10*max(1.,np.linalg.norm(centered)): raise ValueError('score fully explained')
    k=len(treated); alloc=np.array(list(itertools.combinations(range(n),k)))
    def test(v):
        obs=float(v[treated].mean()-np.delete(v,treated).mean())
        null=v[alloc].sum(axis=1)*n/(k*(n-k))-v.sum()/(n-k)
        extreme=int(np.sum(np.abs(null)>=abs(obs)-1e-12*max(1.,float(np.max(np.abs(null))))))
        return dict(effect=obs,p=extreme/len(alloc),extreme=extreme)
    return dict(status='SYNTHETIC_ONLY',scientific_validation='HOLD',external_ingestion='DENY',authorization='NOT_AUTHORIZED',eligible=eligible,excluded=excluded,allocations=len(alloc),unadjusted=test(centered),covariate_residual_score=test(residual),estimand='difference in fixed pre-treatment-covariate residualized score means; not ANCOVA coefficient')
