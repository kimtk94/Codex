"""Independent synthetic common-depth diagnostic, not a production DA method."""
import json, hashlib, platform
from pathlib import Path
import numpy as np
import scipy
from scipy.stats import fisher_exact,binomtest
rng=np.random.default_rng(12070829)
N=10; B=399; R=300
p=np.array([.1,20.,20.,959.9]); p/=p.sum()
out={}
for case,fold in [('absolute_null',1.),('target_4x',4.)]:
    p1=p.copy();p1[0]*=fold;p1/=p1.sum()
    rec=[]
    for i in range(R):
        x=np.vstack([rng.multinomial(1000,p,size=N),rng.multinomial(10000,p1,size=N)])
        y=x.copy();y[N:]=np.array([rng.multivariate_hypergeometric(a,1000) for a in x[N:]])
        assert np.all(y.sum(1)==1000) and np.all(y<=x)
        idx=np.argsort(rng.random((B,2*N)),axis=1)[:,:N];w=np.full((B,2*N),-1/N);np.put_along_axis(w,idx,1/N,axis=1)
        row={}
        for label,t in [('original',x),('common_depth',y)]:
            v=np.log((t[:,0]+1)/(t[:,1]+1));obs=v[N:].mean()-v[:N].mean();perm=(1+np.sum(np.abs(w@v)>=abs(obs)-1e-12))/(B+1)
            a=int((t[:N,0]>0).sum());b=int((t[N:,0]>0).sum())
            row[label]=dict(effect=float(obs),logratio_p=float(perm),prevalence_p=float(fisher_exact([[a,N-a],[b,N-b]]).pvalue),detected=[a,b])
        rec.append(row)
    summary={}
    for label in ('original','common_depth'):
        s={}
        for key in ('logratio_p','prevalence_p'):
            k=sum(r[label][key]<=.05 for r in rec);ci=binomtest(k,R).proportion_ci(.95,method='exact');s[key]=dict(rejections=k,rate=k/R,ci95=[ci.low,ci.high])
        s['median_effect']=float(np.median([r[label]['effect'] for r in rec]));s['detected_fraction']=(np.array([r[label]['detected'] for r in rec]).sum(0)/(N*R)).tolist();summary[label]=s
    out[case]=dict(summary=summary,records=rec)
report=dict(scope='common-depth sensitivity only, not an endorsed production normalization',seed=12070829,n=N,permutations=B,replicates=R,versions=dict(python=platform.python_version(),numpy=np.__version__,scipy=scipy.__version__),results=out,limitations=['Random subsampling discards information, may reduce power, does not solve reference bias or absolute abundance inference.','Independent samples and known synthetic allocation; no clinical or biological validation.'])
path=Path(__file__).with_suffix('.json');path.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:v['summary'] for k,v in out.items()},indent=2));print('hashes',hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),hashlib.sha256(path.read_bytes()).hexdigest())
