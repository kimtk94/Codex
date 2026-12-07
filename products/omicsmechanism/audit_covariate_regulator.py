import json, platform
from pathlib import Path
import numpy as np
from covariate_regulator import evaluate
rng=np.random.default_rng(12071207)
results={}
for effect in (0.,1.5):
    rows=[]
    for _ in range(400):
        c=rng.normal(size=12); a=sorted(rng.choice(12,6,replace=False).tolist()); t=np.zeros(12);t[a]=1
        s=3*c+effect*t+rng.normal(size=12); x=np.stack([100*t,100*t,s,-s])
        r=evaluate(x,['T','R','A','B'],{'T':1,'R':1,'A':1,'B':-1},a,c,perturbed_gene='T',regulator='R',data_class='synthetic')
        rows.append([r[k]['p'] for k in ('unadjusted','covariate_residual_score')])
    results[str(effect)]={'rejections':(np.array(rows)<=.05).sum(0).tolist(),'pvalues':rows}
report=dict(scope='synthetic randomized sharp null or fixed additive alternative; not independent biological validation',seed=12071207,replicates_per_scenario=400,n=12,allocations=924,alpha=.05,python=platform.python_version(),numpy=np.__version__,results=results)
Path('audit.json').write_text(json.dumps(report,indent=2)+'\n')
print({k:v['rejections'] for k,v in results.items()})
