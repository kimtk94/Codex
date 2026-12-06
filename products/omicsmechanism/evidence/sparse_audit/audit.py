"""Synthetic sparse compositional sensitivity audit; not a DA method certification."""
import json, hashlib, math, platform
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import fisher_exact, binomtest
from itertools import combinations

SEED=12070828
R=300
N=10
B=399
ALPHA=.05
rng=np.random.default_rng(SEED)
# Three parts: rare target, reference A, reference B, remainder.
# Absolute expected units are normalized to generate sequencing counts.
base=np.array([.1,20.,20.,959.9])
scenarios={
 'balanced_null':(1.,1.,1000,1000),
 'depth_imbalance_absolute_null':(1.,1.,1000,10000),
 'target_4x':(4.,1.,1000,1000),
 'reference_A_4x_target_unchanged':(1.,4.,1000,1000),
}
methods=[(r,c) for r in (1,2) for c in (.5,1.,5.)]
# Verify two-sided Fisher p-value with full label enumeration (probability ordering).
for a,b in [(0,0),(0,4),(2,3),(4,4),(1,4)]:
 n=4; y=np.array([1]*a+[0]*(n-a)+[1]*b+[0]*(n-b)); total=a+b
 counts=np.bincount([y[list(ix)].sum() for ix in combinations(range(2*n),n)],minlength=n+1)
 obs=counts[a]; exact=counts[(counts<=obs)&(counts>0)].sum()/math.comb(2*n,n)
 assert abs(exact-fisher_exact([[a,n-a],[b,n-b]]).pvalue)<1e-12
out={}
for scenario,(target_fold,ref_fold,depth0,depth1) in scenarios.items():
  p0=base/base.sum(); alt=base.copy(); alt[0]*=target_fold; alt[1]*=ref_fold; p1=alt/alt.sum()
  records=[]
  for rep in range(R):
    x=np.vstack([rng.multinomial(depth0,p0,size=N),rng.multinomial(depth1,p1,size=N)])
    # Random allocations with replacement, +1 correction. Shared allocations across methods.
    order=np.argsort(rng.random((B,2*N)),axis=1)[:,:N]
    w=np.full((B,2*N),-1/N); np.put_along_axis(w,order,1/N,axis=1)
    v=np.stack([np.log((x[:,0]+c)/(x[:,r]+c)) for r,c in methods],axis=1)
    obs=v[N:].mean(axis=0)-v[:N].mean(axis=0)
    null=w@v
    p=(1+(np.abs(null)>=np.abs(obs)-1e-12).sum(axis=0))/(B+1)
    a=int((x[:N,0]>0).sum()); b=int((x[N:,0]>0).sum())
    prev=fisher_exact([[a,N-a],[b,N-b]]).pvalue
    records.append(dict(effect=obs.tolist(),p=p.tolist(),prevalence_p=prev,detected_control=a,detected_treated=b))
  effects=np.array([v['effect'] for v in records]); ps=np.array([v['p'] for v in records]); prev=np.array([v['prevalence_p'] for v in records]);
  def summary(p):
    k=int((p<=ALPHA).sum()); ci=binomtest(k,R).proportion_ci(.95,method='exact'); return dict(rejections=k,rate=k/R,ci95=[ci.low,ci.high])
  out[scenario]=dict(target_absolute_fold=target_fold,reference_A_absolute_fold=ref_fold,depth=[depth0,depth1],true_logratios=[math.log(target_fold/ref_fold),math.log(target_fold)],expected_prevalence=[1-(1-p0[0])**depth0,1-(1-p1[0])**depth1],observed_prevalence=[sum(v['detected_control'] for v in records)/(R*N),sum(v['detected_treated'] for v in records)/(R*N)],prevalence=summary(prev),methods=[dict(reference='A' if r==1 else 'B',pseudocount=c,median_log_ratio_effect=float(np.median(effects[:,i])),**summary(ps[:,i])) for i,(r,c) in enumerate(methods)],reference_disagreement_at_1=int(((ps[:,1]<=ALPHA)!=(ps[:,4]<=ALPHA)).sum()),pseudocount_disagreement_A=int((np.any(ps[:,:3]<=ALPHA,axis=1)&~np.all(ps[:,:3]<=ALPHA,axis=1)).sum()),records=records)
assert all(len(v['records'])==R for v in out.values())
report=dict(scope='synthetic multinomial counts; unadjusted single target; not biological validation or production DA',seed=SEED,replicates_per_scenario=R,group_n=N,permutations=B,alpha=ALPHA,versions=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__),fisher_oracle_cases=5,results=out,limitations=['Depth imbalance violates exchangeability of observed count-derived statistics even when absolute target is unchanged.','Reference A shift changes true target/A ratio; rejection is not false positive for that ratio estimand.','Presence measures detection, not biological absence. No structural-zero classification or absolute abundance inference.','No covariates, multiple-testing family, established DA package comparison or biological data.'])
Path(__file__).with_name('audit.json').write_text(json.dumps(report,indent=2)+'\n')
for name,v in out.items(): print(name, 'det',v['observed_prevalence'],'fisher',v['prevalence']['rejections'],'methods',[(m['reference'],m['pseudocount'],m['rejections'],round(m['median_log_ratio_effect'],3)) for m in v['methods']], 'ref discord',v['reference_disagreement_at_1'],'pc discord',v['pseudocount_disagreement_A'])
for name in ('audit.py','audit.json'): print(name,hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest())
