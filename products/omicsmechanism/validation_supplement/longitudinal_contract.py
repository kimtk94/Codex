"""Synthetic descriptive balanced longitudinal prototype, no scientific authorization."""
import numpy as np

def summarize(host, microbe, visits, covariates=None):
    """Records: {subject, visit, value}; values are synthetic log expression/log ratio.
    Prespecified complete common visit grid; no automatic dropping or imputation.
    No p-values; no inference; excludes functional-prediction input by schema.
    """
    def need(ok,msg):
        if not ok: raise ValueError(msg)
    need(type(visits) is list and 2<=len(visits)<=20 and all(type(v) is str and v and v.strip()==v for v in visits) and len(set(visits))==len(visits),'visit schema')
    def indexed(records):
        need(type(records) is list and 1<=len(records)<=2000,'record cap')
        a={}
        for r in records:
            need(type(r) is dict and set(r)=={'subject','visit','value'},'record schema')
            s,v,x=r['subject'],r['visit'],r['value']
            need(type(s) is str and s and s.strip()==s and type(v) is str and v in visits,'invalid key')
            need(type(x) in (float,int) and abs(x)<=1e100 and np.isfinite(x),'invalid value')
            need((s,v) not in a,'duplicate subject/visit')
            a[s,v]=float(x)
        return a
    h,m=indexed(host),indexed(microbe)
    need(h.keys()==m.keys(),'unmatched keys')
    subjects=sorted({s for s,v in h}); n,t=len(subjects),len(visits)
    need(3<=n<=100,'subject cap')
    need(set(h)=={(s,v) for s in subjects for v in visits},'incomplete grid')
    def arr(a): return np.array([[a[s,v] for v in visits] for s in subjects])
    x,y=arr(m),arr(h)
    def centered(a): return a-a.mean()
    def within(a): return a-a.mean(1,keepdims=True)
    def twoway(a): return within(a)-a.mean(0,keepdims=True)+a.mean()
    def corr(a,b,scale_a,scale_b):
        a,b=a.ravel(),b.ravel(); na,nb=np.linalg.norm(a),np.linalg.norm(b)
        if na<=1e-12*max(scale_a,1e-300) or nb<=1e-12*max(scale_b,1e-300):return None
        return float(np.clip(np.dot(a/na,b/nb),-1,1))
    # Center and scale before projections for stability. The near-zero tolerance
    # is relative to centered input variation, not a fitted biological threshold.
    x,y=centered(x),centered(y); sx,sy=np.linalg.norm(x),np.linalg.norm(y)
    rows={'pooled':corr(x,y,sx,sy),'between':corr(centered(x.mean(1)),centered(y.mean(1)),sx,sy),'within':corr(within(x),within(y),sx,sy),'within_time':corr(twoway(x),twoway(y),sx,sy)}
    if covariates is not None:
        need(type(covariates) is dict and 1<=len(covariates)<=5 and all(type(k) is str and k for k in covariates),'covariate schema')
        basis=[]
        for name, rec in sorted(covariates.items()):
            c=indexed(rec); need(c.keys()==h.keys(),'covariate unmatched')
            a=centered(arr(c)); d=twoway(a).ravel(); original=np.linalg.norm(a)
            for _ in range(2):
                for q in basis:d-=q*np.dot(q,d)
            norm=np.linalg.norm(d); need(norm>1e-10*max(original,1e-300),'rank deficient covariate');basis.append(d/norm)
        need((n-1)*(t-1)-len(basis)>=3,'insufficient residual df')
        a,b=twoway(x).ravel(),twoway(y).ravel()
        for q in basis:a-=q*np.dot(q,a);b-=q*np.dot(q,b)
        rows['within_time_covariate']=corr(a,b,sx,sy)
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',subjects=n,visits=visits[:],matched_rows=n*t,correlations=rows,association_inference_authorized=False,causal_inference_authorized=False)
