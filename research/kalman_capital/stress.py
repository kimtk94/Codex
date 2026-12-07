"""Paired monthly block bootstrap and aggregate validation; no strategy promotion."""
import argparse, json, pathlib, sys, hashlib
import numpy as np
import pandas as pd
from portfolio_batch import EXPERIMENTS, POLICIES, HORIZONS, POLICY, dump, sha
BLOCKS=(1,3,6)
DRAWS=1000
SEED=20261207

def indices(n,block,draws=DRAWS):
    rng=np.random.default_rng(SEED+block)
    a=rng.integers(0,n,size=(draws,int(np.ceil(n/block))))
    return ((a[:,:,None]+np.arange(block))%n).reshape(draws,-1)[:,:n]

def bootstrap(input_dir,out,h):
    out.mkdir(parents=True,exist_ok=True)
    s=pd.read_csv(input_dir/"summary.csv");m=pd.read_csv(input_dir/"monthly.csv")
    ids=s.loc[s.horizon.eq(h),"id"].sort_values().tolist()
    if len(ids)!=504 or len(set(ids))!=504:raise ValueError("HORIZON_GRID_MISMATCH")
    m=m[m.id.isin(ids)&(m.month<"2026-12")]
    a=m.pivot(index="month",columns="id",values="return").reindex(columns=ids)
    b=m.pivot(index="month",columns="id",values="matched_spy").reindex(index=a.index,columns=ids)
    q=m.pivot(index="month",columns="id",values="matched_qqq").reindex(index=a.index,columns=ids)
    if len(a)!=119 or a.isna().any().any() or b.isna().any().any() or q.isna().any().any():raise ValueError("MONTHLY_COVERAGE_HOLD")
    rows=[]
    for block in BLOCKS:
        sample=indices(len(a),block)
        for start in range(0,len(ids),16):
            stop=min(start+16,len(ids))
            x=a.iloc[:,start:stop].to_numpy()[sample]
            spy=b.iloc[:,start:stop].to_numpy()[sample]
            qqq=q.iloc[:,start:stop].to_numpy()[sample]
            path=np.cumprod(1+x,axis=1)
            peak=np.maximum.accumulate(np.concatenate([np.ones((DRAWS,1,stop-start)),path],axis=1),axis=1)[:,1:]
            mdd=np.min(path/peak-1,axis=1)
            result=path[:,-1,:]-1
            bs=np.prod(1+spy,axis=1)-1
            bq=np.prod(1+qqq,axis=1)-1
            for j,i in enumerate(range(start,stop)):
                ret=result[:,j];p05=float(np.quantile(ret,.05))
                rows.append({"id":ids[i],"horizon":h,"block_months":block,"draws":DRAWS,"months":len(a),"seed":SEED+block,"terminal_p05":p05,"terminal_median":float(np.median(ret)),"terminal_p95":float(np.quantile(ret,.95)),"terminal_cvar05":float(ret[ret<=p05].mean()),"monthly_mdd_p05":float(np.quantile(mdd[:,j],.05)),"loss_probability":float(np.mean(ret<0)),"underperform_matched_spy_probability":float(np.mean(ret<bs[:,j])),"underperform_matched_qqq_probability":float(np.mean(ret<bq[:,j])),"scientific_status":"HOLD"})
    pd.DataFrame(rows).to_csv(out/"stress.csv",index=False,float_format="%.12g")
    dump(out/"stress_receipt.json",{"research_only":True,"scientific_acceptance":"HOLD","horizon":h,"rows":len(rows),"input_summary_sha256":sha(input_dir/"summary.csv"),"input_monthly_sha256":sha(input_dir/"monthly.csv"),"method":"paired circular monthly block bootstrap, not independent forward validation; partial Dec 2026 excluded; monthly MDD is not daily MDD"})
    print("STRESS",h,len(rows),flush=True)

def validate(input_dir,stress_dir,out):
    out.mkdir(parents=True,exist_ok=True)
    s=pd.read_csv(input_dir/"summary.csv");a=pd.read_csv(input_dir/"annual.csv");m=pd.read_csv(input_dir/"monthly.csv")
    receipt=json.loads((input_dir/"receipt.json").read_text())
    expected={f"{r}_h{h}_train{y}__{method}__p{k}__c{c}" for h,r,y in EXPERIMENTS for method,k,c in POLICIES}
    if len(s)!=2016 or set(s.id)!=expected or s.id.duplicated().any():raise ValueError("SUMMARY_GRID")
    if len(a)!=20160 or a.duplicated(["id","year"]).any() or set(a.id)!=expected or not a.groupby("id").year.apply(lambda x:set(x)==set(range(2017,2027))).all():raise ValueError("ANNUAL_GRID")
    if len(m)!=241920 or m.duplicated(["id","month"]).any() or set(m.id)!=expected or not m.groupby("id").month.apply(lambda x:set(x)==set(pd.period_range("2017-01","2026-12",freq="M").astype(str))).all():raise ValueError("MONTHLY_GRID")
    if not np.isfinite(s.select_dtypes(include="number")).all().all():raise ValueError("NONFINITE_SUMMARY")
    if not ((s.min_cash>=-1e-7)&(s.max_open_exposure<=1+1e-9)&(s.max_positions_observed<=s.max_positions)&(s.daily_close_mdd<=1e-10)&(s["return"]>=-1)&(s.scientific_status=="HOLD")).all():raise ValueError("LEDGER_CONSTRAINT")
    idx=s.set_index("id").sort_index()
    for frame,label in [(a,"ANNUAL"),(m,"MONTHLY")]:
        comp=(1+frame["return"]).groupby(frame.id).prod().sort_index()-1
        if not np.allclose(comp,idx["return"],rtol=1e-8,atol=1e-8):raise ValueError(label+"_COMPOUND_RECONCILIATION")
    rows=[]
    for h in HORIZONS:
        p=stress_dir/f"stress-{h}";r=json.loads((p/"stress_receipt.json").read_text())
        if r["horizon"]!=h or r["rows"]!=1512 or r["input_summary_sha256"]!=sha(input_dir/"summary.csv") or r["input_monthly_sha256"]!=sha(input_dir/"monthly.csv"):raise ValueError("STRESS_INPUT_MISMATCH")
        rows.append(pd.read_csv(p/"stress.csv"))
    stress=pd.concat(rows,ignore_index=True)
    if len(stress)!=6048 or stress.duplicated(["id","block_months"]).any() or set(stress.id)!=expected or set(stress.block_months)!=set(BLOCKS) or not stress.groupby("id").block_months.apply(lambda x:set(x)==set(BLOCKS)).all():raise ValueError("STRESS_GRID")
    if not np.isfinite(stress.select_dtypes(include="number")).all().all() or not stress.filter(like="probability").apply(lambda x:x.between(0,1)).all().all():raise ValueError("STRESS_NUMERIC")
    stress.to_csv(out/"stress_all.csv",index=False)
    grouped=s.groupby(["method","horizon","cost_bp"]).agg(cases=("id","size"),median_cagr=("cagr","median"),median_mdd=("daily_close_mdd","median"),median_excess_spy=("excess_matched_spy","median"),positive_return=("return",lambda x:int((x>0).sum())),positive_excess=("excess_matched_spy",lambda x:int((x>0).sum()))).reset_index()
    grouped.to_csv(out/"method_summary.csv",index=False)
    dump(out/"final_receipt.json",{**POLICY,"status":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","portfolio_cases":len(s),"annual_rows":len(a),"monthly_rows":len(m),"stress_cells":len(stress),"bootstrap_draws_per_cell":DRAWS,"portfolio_constraints_verified":True,"compounding_reconciled":True,"source_receipt_sha256":sha(input_dir/"receipt.json"),"snapshot_comparison":receipt["snapshot_comparison"],"portfolio_summary_sha256":sha(input_dir/"summary.csv"),"positive_cases":int((s["return"]>0).sum()),"positive_excess_matched_spy":int((s.excess_matched_spy>0).sum()),"raw_data_published":False})
    print("VALIDATED",len(s),len(a),len(m),len(stress),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("action",choices=["bootstrap","validate"]);p.add_argument("--input",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--horizon",type=int);p.add_argument("--stress",type=pathlib.Path);a=p.parse_args()
    if a.action=="bootstrap":bootstrap(a.input,a.out,a.horizon)
    else:validate(a.input,a.stress,a.out)
