"""Integrated aggregate grid and joint multiplicity diagnostics."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from engine import EXPERIMENTS,POLICIES,HORIZONS,POLICY,dump,sha
from multiplicity import joint,BLOCKS,BENCH,DRAWS

def ids():
    return {f"h{h}_{m}_{y}y_{f}__{g}__{s}__k{k}__{r}__c{c}" for h,m,y,f in EXPERIMENTS for g,s,k,r,c in POLICIES}

def grid(inp,smoke=False):
    s=pd.read_csv(inp/"summary.csv");a=pd.read_csv(inp/"annual.csv");m=pd.read_csv(inp/"monthly.csv")
    f=pd.read_csv(inp/"folds.csv")
    expected=ids() if not smoke else {x for x in ids() if x.startswith("h4_logistic_3y_price_only__")}
    n=len(expected);groups={i.split("__")[0] for i in expected}
    assert len(s)==n and s.id.is_unique and set(s.id)==expected
    assert len(a)==n*10 and set(a.id)==expected and not a.duplicated(["id","year"]).any()
    assert a.groupby("id").year.apply(lambda x:set(x)==set(range(2017,2027))).all()
    months=set(pd.period_range("2017-01","2026-12",freq="M").astype(str))
    assert len(m)==n*120 and set(m.id)==expected and not m.duplicated(["id","month"]).any()
    assert m.groupby("id").month.apply(lambda x:set(x)==months).all()
    assert len(f)==len(groups)*10 and set(f.group)==groups and not f.duplicated(["group","year"]).any()
    assert f.groupby("group").year.apply(lambda x:set(x)==set(range(2017,2027))).all()
    assert (pd.to_datetime(f.train_last_exit)<pd.to_datetime(f.year.astype(str)+"-01-01")-pd.DateOffset(years=1)).all()
    assert (pd.to_datetime(f.calibration_last_exit)<pd.to_datetime(f.test_first_signal)).all()
    assert (f.inference>=f.evaluated).all() and (f.evaluated>0).all()
    assert np.isfinite(s.select_dtypes(include="number")).all().all()
    assert ((s.min_cash>=-1e-7)&(s.max_open_exposure<=1+1e-9)&(s.max_positions_observed<=s.slots)&(s.daily_close_mdd<=1e-10)&(s["return"]>=-1)&(s.fees>=0)&(s.scientific_status=="HOLD")).all()
    idx=s.set_index("id").sort_index()
    for data,col,key in [(a,"return","return"),(m,"return","return"),(m,"matched_spy","matched_spy_return"),(m,"matched_qqq","matched_qqq_return")]:
        z=(1+data[col]).groupby(data.id).prod().sort_index()-1
        assert np.allclose(z,idx[key],rtol=1e-8,atol=1e-8)
    receipt=json.loads((inp/"integrated_receipt.json").read_text())
    assert receipt["counts"]=={"summary":len(s),"annual":len(a),"monthly":len(m),"folds":len(f)}
    return s,a,m,f,receipt

def stress(inp,out,benchmark,block,smoke=False):
    out.mkdir(parents=True,exist_ok=True)
    s=pd.read_csv(inp/"summary.csv");m=pd.read_csv(inp/"monthly.csv")
    expected=ids() if not smoke else {x for x in ids() if x.startswith("h4_logistic_3y_price_only__")}
    assert len(s)==len(expected) and set(s.id)==expected and s.id.is_unique
    ids_sorted=sorted(expected)
    m=m[m.month<"2026-12"]
    a=m.pivot(index="month",columns="id",values="return").reindex(columns=ids_sorted)
    b=m.pivot(index="month",columns="id",values="matched_"+benchmark).reindex(index=a.index,columns=ids_sorted)
    assert a.shape==(119,len(expected)) and np.isfinite(a.to_numpy()).all() and np.isfinite(b.to_numpy()).all()
    obs,se,t,raw,adj,valid=joint((a-b).to_numpy(float),block)
    z=pd.DataFrame({"id":ids_sorted,"benchmark":benchmark,"block_months":block,"mean_monthly_excess":obs,"bootstrap_se":se,"studentized":np.where(valid,t,np.nan),"p_unadjusted":raw,"p_max_adjusted":adj,"evaluable":valid,"scientific_status":"HOLD"})
    z.to_csv(out/"stress.csv",index=False,float_format="%.12g")
    dump(out/"stress_receipt.json",{**POLICY,"rows":len(z),"benchmark":benchmark,"block_months":block,"draws":DRAWS,"evaluable":int(valid.sum()),"nominal_005":int((raw<.05).sum()),"adjusted_005":int((adj<.05).sum()),"summary_sha256":sha(inp/"summary.csv"),"monthly_sha256":sha(inp/"monthly.csv")})
    print("INTEGRATED_STRESS",benchmark,block,len(z),int((adj<.05).sum()),flush=True)

def aggregate(inp,stress_dir,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    s,a,m,f,r=grid(inp)
    assert sha(prior)=="ebf02446a0450fb0987ea3ce505cf9a549671df8d10c2c9c9afa022b3685c989"
    previous=json.loads(prior.read_text())
    assert previous["scientific_acceptance"]=="HOLD" and previous["ablation_models"]==144
    multi=[];receipts=[]
    for bench in BENCH:
        for block in BLOCKS:
            p=stress_dir/f"integrated-stress-{bench}-{block}"
            r1=json.loads((p/"stress_receipt.json").read_text())
            z=pd.read_csv(p/"stress.csv")
            assert len(z)==3456 and z.id.is_unique and set(z.id)==ids()
            assert set(z.benchmark)=={bench} and set(z.block_months)=={block}
            assert r1["rows"]==len(z) and r1["summary_sha256"]==sha(inp/"summary.csv") and r1["monthly_sha256"]==sha(inp/"monthly.csv")
            valid=z.evaluable
            assert z.loc[valid,"p_max_adjusted"].between(0,1).all() and z.loc[valid,"p_unadjusted"].between(0,1).all()
            assert (z.loc[valid,"p_max_adjusted"]>=z.loc[valid,"p_unadjusted"]-1e-10).all()
            assert z.loc[~valid,"p_max_adjusted"].isna().all()
            multi.append(z);receipts.append(r1)
    q=pd.concat(multi,ignore_index=True)
    assert len(q)==20736 and not q.duplicated(["id","benchmark","block_months"]).any()
    robust=q.assign(passed=q.evaluable&q.p_max_adjusted.lt(.05)).groupby("id").passed.all()
    q.to_csv(out/"multiplicity_all.csv",index=False)
    s=s.assign(excess_spy=s["return"]-s.matched_spy_return,excess_qqq=s["return"]-s.matched_qqq_return)
    for key in ("gate","sizing","risk","family","horizon","cost_bp"):
        s.groupby(key).agg(cases=("id","size"),median_cagr=("cagr","median"),median_mdd=("daily_close_mdd","median"),median_exposure=("avg_open_exposure","median"),positive=("return",lambda x:int((x>0).sum())),positive_spy_excess=("excess_spy",lambda x:int((x>0).sum()))).reset_index().to_csv(out/f"{key}_summary.csv",index=False)
    dump(out/"final_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","portfolios":len(s),"annual_rows":len(a),"monthly_rows":len(m),"model_folds":len(f),"multiplicity_cells":len(q),"joint_families":6,"bootstrap_draws_per_cell":DRAWS,"robust_all_six_adjusted_005":int(robust.sum()),"positive_cases":int((s["return"]>0).sum()),"positive_spy_excess":int((s.excess_spy>0).sum()),"zero_trade_cases":int(s.roundtrips.eq(0).sum()),"cash_position_compounding_verified":True,"prior_receipt_sha256":sha(prior),"source_manifest_sha256":r["input_manifest_sha256"],"summary_sha256":sha(inp/"summary.csv"),"independent_stock_prices_certified":0,"prospective_evidence_verified":0,"raw_predictions_published":False})
    print("INTEGRATED_VALIDATED",len(s),len(q),int(robust.sum()),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("check");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--smoke",action="store_true")
    a=sub.add_parser("stress");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,required=True);a.add_argument("--benchmark",choices=BENCH,required=True);a.add_argument("--block",type=int,choices=BLOCKS,required=True);a.add_argument("--smoke",action="store_true")
    a=sub.add_parser("aggregate")
    for n in ("input","stress","prior","out"):a.add_argument("--"+n,type=pathlib.Path,required=True)
    z=p.parse_args()
    if z.action=="check":print("GRID_PASS",len(grid(z.input,z.smoke)[0]),flush=True)
    elif z.action=="stress":stress(z.input,z.out,z.benchmark,z.block,z.smoke)
    else:aggregate(z.input,z.stress,z.prior,z.out)
