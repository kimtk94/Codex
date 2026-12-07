"""Joint centered block bootstrap, exploratory max-statistic multiplicity audit."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from strategy_batch import dump,sha,POLICY

SEED=20261207
DRAWS=2000
BLOCKS=(1,3,6)
BENCH=("spy","qqq")

def joint(x,block,draws=DRAWS):
    n,k=x.shape
    rng=np.random.default_rng(SEED+block)
    starts=rng.integers(0,n,size=(draws,int(np.ceil(n/block))))
    sample=((starts[:,:,None]+np.arange(block))%n).reshape(draws,-1)[:,:n]
    counts=np.zeros((draws,n),float)
    np.add.at(counts,(np.repeat(np.arange(draws),n),sample.ravel()),1)
    observed=x.mean(axis=0)
    boot=counts@(x-observed)/n
    se=boot.std(axis=0,ddof=1)
    valid=np.isfinite(se)&(se>1e-12)
    t=np.divide(observed,se,out=np.zeros(k),where=valid)
    z=np.divide(boot,se,out=np.zeros_like(boot),where=valid)
    max_t=z[:,valid].max(axis=1) if valid.any() else np.zeros(draws)
    raw=np.full(k,np.nan);adj=np.full(k,np.nan)
    raw[valid]=(1+(z[:,valid]>=t[None,valid]).sum(axis=0))/(draws+1)
    adj[valid]=(1+(max_t[:,None]>=t[None,valid]).sum(axis=0))/(draws+1)
    assert np.all(adj[valid]>=raw[valid])
    return observed,se,t,raw,adj,valid

def run(inp,out,bench,block):
    out.mkdir(parents=True,exist_ok=True)
    m=pd.read_csv(inp/"monthly.csv");s=pd.read_csv(inp/"summary.csv")
    assert len(s)==2016 and s.id.nunique()==2016
    ids=sorted(s.id)
    m=m[m.month<"2026-12"]
    a=m.pivot(index="month",columns="id",values="return").reindex(columns=ids)
    b=m.pivot(index="month",columns="id",values="matched_"+bench).reindex(index=a.index,columns=ids)
    assert a.shape==(119,2016) and np.isfinite(a.to_numpy()).all() and np.isfinite(b.to_numpy()).all()
    # Arithmetic monthly excess (not cumulative excess). Benchmarks are exposure-matched,
    # frictionless diagnostics from Batch02, not independent or investable portfolios.
    obs,se,t,raw,adj,valid=joint((a-b).to_numpy(float),block)
    frame=pd.DataFrame({"id":ids,"benchmark":bench,"block_months":block,"draws":DRAWS,
      "mean_monthly_excess":obs,"bootstrap_se":se,"studentized":np.where(valid,t,np.nan),
      "p_unadjusted":raw,"p_max_adjusted":adj,"evaluable":valid,
      "scientific_status":"HOLD"})
    frame.to_csv(out/"multiplicity.csv",index=False,float_format="%.12g")
    dump(out/"multiplicity_receipt.json",{**POLICY,"benchmark":bench,"block_months":block,"rows":len(frame),"evaluable":int(valid.sum()),"nominal_005":int((raw<.05).sum()),"max_adjusted_005":int((adj<.05).sum()),"summary_sha256":sha(inp/"summary.csv"),"monthly_sha256":sha(inp/"monthly.csv"),"method":"centered circular monthly block bootstrap joint max standardized mean; separate family per block length and benchmark; retrospective sensitivity, no formal DSR or new alpha approval"})
    print("MULTIPLICITY",bench,block,len(frame),int((adj<.05).sum()),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--benchmark",choices=BENCH,required=True);p.add_argument("--block",type=int,choices=BLOCKS,required=True);a=p.parse_args()
    run(a.input,a.out,a.benchmark,a.block)
