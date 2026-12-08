"""Cross-batch joint multiplicity and lagged rank diagnostics, not a live selector."""
import argparse,json,pathlib,sys
import numpy as np
import pandas as pd
from distribution import POLICY,dump,sha
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_strategy"))
from multiplicity import joint,DRAWS as BOOT_DRAWS,BLOCKS,BENCH
SOURCES={
 "b02":("2c051c71e57a25934b0457d33f68bbedabe807c0989ef96f23a9db96496adc42","6191dda81ee0311cb171298aca97efc1a979821d20d9df52cc370c21dcb7eb9a",2016),
 "b06":("bfb0871d8c02e39e0c58d4b6517fd15a117da3b4143ad5471959362c6a51500e","6bc1cc1550fe39b286be500b301514c7d96de8cdbdc05f091a5d4bd6687990e7",3456)}
MONTHS=pd.period_range("2017-01","2026-11",freq="M")
COHORTS=("b02","b06","combined")
COSTS=(20,40,80)
LOOKBACKS=(24,36)
RANKS=("mean","risk_scaled")
TOPS=(1,5,20)
YEARS=tuple(range(2020,2027))
def read_paths(path,tag,bench):
    hs,hm,n=SOURCES[tag]
    if sha(path/"summary.csv")!=hs or sha(path/"monthly.csv")!=hm:raise ValueError("PINNED_INPUT_HASH:"+tag)
    s=pd.read_csv(path/"summary.csv");m=pd.read_csv(path/"monthly.csv")
    assert len(s)==n and s.id.is_unique
    ids=sorted(s.id);s=s.set_index("id").loc[ids]
    assert set(s.cost_bp)==set(COSTS) and s.groupby("cost_bp").size().eq(n//3).all()
    m=m[m.month<"2026-12"]
    assert len(m)==119*n and not m.duplicated(["id","month"]).any()
    a=m.pivot(index="month",columns="id",values="return").reindex(columns=ids)
    b=m.pivot(index="month",columns="id",values="matched_"+bench).reindex(index=a.index,columns=ids)
    a.index=pd.PeriodIndex(a.index,freq="M");b.index=a.index
    assert a.index.equals(MONTHS) and a.shape==(119,n)
    x=a-b
    assert np.isfinite(x.to_numpy()).all()
    x.columns=[tag+":"+i for i in ids]
    s.index=x.columns;s["batch"]=tag
    return x,s

def lagged_rank(train,test,method,top):
    assert list(train.columns)==list(test.columns) and train.index.max()<test.index.min()
    score=train.mean()
    if method=="risk_scaled":
        sd=train.std(ddof=1);score=score/sd.where(sd>1e-12)
    # Only training scores determine selected strategy IDs.
    score=score.dropna().sort_index().sort_values(ascending=False,kind="stable")
    if len(score)<top:raise ValueError("INSUFFICIENT_RANK_SUPPORT")
    ids=score.iloc[:top].index
    future=test.mean()
    chosen=future.loc[ids]
    return {"evaluable":len(score),"selected":len(ids),"train_mean_score":float(score.loc[ids].mean()),
            "future_selected_mean":float(chosen.mean()),"future_all_evaluable_mean":float(future.loc[score.index].mean()),
            "future_selected_minus_all":float(chosen.mean()-future.loc[score.index].mean()),
            "selected_positive_fraction":float(chosen.gt(0).mean()),
            "selected_ids_sha256":__import__("hashlib").sha256(json.dumps(list(ids)).encode()).hexdigest()}

def dynamic(x,s,bench,cost):
    rows=[]
    for cohort in COHORTS:
        ids=s.index[s.cost_bp.eq(cost)&(s.batch.eq(cohort) if cohort!="combined" else True)]
        z=x.loc[:,ids]
        for year in YEARS:
            lo=pd.Period(f"{year}-01",freq="M")
            test=z[(z.index>=lo)&(z.index<lo+12)]
            assert len(test)==(11 if year==2026 else 12)
            for look in LOOKBACKS:
                train=z[(z.index>=lo-look)&(z.index<lo)]
                assert len(train)==look
                for method in RANKS:
                    for top in TOPS:
                        rows.append({"benchmark":bench,"cost_bp":cost,"cohort":cohort,"year":year,
                                     "lookback_months":look,"method":method,"top":top,"train_last":str(train.index.max()),
                                     "test_first":str(test.index.min()),"test_months":len(test),
                                     **lagged_rank(train,test,method,top),"scientific_status":"HOLD"})
    return pd.DataFrame(rows)

def run(p2,p6,out,bench,block,cost):
    out.mkdir(parents=True,exist_ok=True)
    a,s=read_paths(p2,"b02",bench);b,t=read_paths(p6,"b06",bench)
    x=pd.concat([a,b],axis=1);meta=pd.concat([s,t])
    assert x.shape==(119,5472) and x.columns.is_unique
    obs,se,stat,raw,adj,valid=joint(x.to_numpy(float),block)
    p=pd.DataFrame({"id":x.columns,"batch":meta.batch.to_numpy(),"cost_bp":meta.cost_bp.to_numpy(),
                    "benchmark":bench,"block_months":block,"mean_monthly_excess":obs,"bootstrap_se":se,
                    "studentized":np.where(valid,stat,np.nan),"p_unadjusted":raw,"p_max_adjusted":adj,
                    "evaluable":valid,"scientific_status":"HOLD"})
    d=dynamic(x,meta,bench,cost)
    assert len(p)==5472 and len(d)==252
    p.to_csv(out/"joint.csv",index=False,float_format="%.12g")
    d.to_csv(out/"dynamic.csv",index=False,float_format="%.12g")
    dump(out/"cross_receipt.json",{**POLICY,"benchmark":bench,"block_months":block,"dynamic_cost_bp":cost,
      "joint_cells":len(p),"dynamic_cells":len(d),"draws":BOOT_DRAWS,"nominal_005":int((raw<.05).sum()),
      "adjusted_005":int((adj<.05).sum()),"sources":{k:list(v) for k,v in SOURCES.items()},
      "separate_vendor_snapshots":True,"combined_universe":"two historical research families only, not all possible models",
      "dynamic_selection":"lagged ranking of previously simulated paths; no account switch, cost or actual portfolio replay",
      "joint_method":"common-month centered bootstrap diagnostic; source differences not eliminated"})
    print("CROSS_BATCH",bench,block,cost,len(p),len(d),int((adj<.05).sum()),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for x in ("batch02","batch06","out"):p.add_argument("--"+x,type=pathlib.Path,required=True)
    p.add_argument("--benchmark",choices=BENCH,required=True);p.add_argument("--block",type=int,choices=BLOCKS,required=True);p.add_argument("--cost",type=int,choices=COSTS,required=True)
    a=p.parse_args();run(a.batch02,a.batch06,a.out,a.benchmark,a.block,a.cost)
