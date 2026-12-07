import json, random, platform
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path
from covariate_score_bridge import exact_residual, pin, run
from test_covariate_score_bridge import Tests
rng=random.Random(2026120706)
checks=[]
for n,k in [(6,3),(7,3),(8,4),(9,4),(10,5)]:
    for j in range(12):
        c=[F(rng.randrange(-10,11),3) for _ in range(n)]
        if len(set(c))==1: c[0]+=1
        t=sorted(rng.sample(range(n),k));s=[F(rng.randrange(-30,31),7) for _ in range(n)]
        pairs=list(combinations(range(n),2))
        b=sum((s[i]-s[j])*(c[i]-c[j]) for i,j in pairs)/sum((c[i]-c[j])**2 for i,j in pairs)
        r=[a-b*v for a,v in zip(s,c)]
        if len(set(r))==1:continue
        def stat(a):return sum(r[i] for i in a)/k-sum(r[i] for i in range(n) if i not in a)/(n-k)
        obs=stat(t);alloc=list(combinations(range(n),k));extreme=sum(abs(stat(a))>=abs(obs) for a in alloc)
        out=exact_residual(s,c,t)
        assert out['effect']==float(obs) and out['extreme']==extreme and out['p']==float(F(extreme,len(alloc)))
        checks.append(dict(n=n,treated=k,allocations=len(alloc),extreme=extreme,p=out['p'],effect=out['effect']))
a=Tests();a.setUp();result=a.go()
for name,obj in [('config',a.c),('metadata',a.m),('covariates',a.v),('inputs',a.x),('results',result),('oracle',dict(seed=2026120706,comparisons=len(checks),matches=len(checks),rows=checks,python=platform.python_version()))]:Path(name+'.json').write_text(json.dumps(obj,indent=2,allow_nan=False)+'\n')
print('oracle',len(checks),'matches');print('pin',a.h);print('MRR', {m:v['mrr'] for m,v in result['benchmark']['paired']['methods'].items()});print('nulls',{m:v['contrast_any_positive_bounds'] for m,v in result['benchmark']['null_by_method'].items()});print('missing',len(result['benchmark']['missing_method_outcomes']));print('case1',result['rows'][0]['methods']['signed_mean'])
