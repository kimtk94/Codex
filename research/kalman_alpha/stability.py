"""Prior validated portfolio time-stability and rolling rank persistence diagnostics."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from alpha import POLICY,dump,sha
SUMMARY_HASH="2c051c71e57a25934b0457d33f68bbedabe807c0989ef96f23a9db96496adc42"
MONTHLY_HASH="6191dda81ee0311cb171298aca97efc1a979821d20d9df52cc370c21dcb7eb9a"
BENCH=("spy","qqq")
COSTS=(20,40,80)
LOOKBACK=(24,36)
METRICS=("mean_excess","risk_scaled_excess")
TEST_YEARS=tuple(range(2020,2027))
WINDOWS=("full","era_2017_2019","era_2020_2022","era_2023_2026")+tuple(f"exclude_{y}" for y in range(2017,2027))
MONTHS=pd.period_range("2017-01","2026-11",freq="M")
def window_mask(months,name):
    if name=="full":return np.ones(len(months),bool)
    if name.startswith("exclude_"):return months.year!=int(name.split("_")[-1])
    _,a,b=name.split("_");return (months.year>=int(a))&(months.year<=int(b))
def rank_persistence(train,test,method):
    # All ranking uses previous matured monthly path observations only.
    if train.shape[1]!=test.shape[1] or list(train.columns)!=list(test.columns):raise ValueError("PATH_ALIGNMENT")
    score=train.mean()
    if method=="risk_scaled_excess":
        sd=train.std(ddof=1)
        score=score/sd.where(sd>1e-12)
    future=test.mean()
    valid=score.notna()&future.notna()
    s=score[valid].sort_index();f=future[valid].reindex(s.index)
    if len(s)<20:raise ValueError("INSUFFICIENT_RANK_SUPPORT")
    top_n=max(1,len(s)//10)
    ranked=s.sort_values(ascending=False,kind="stable")
    # Ties broken by stable ID only, never by future score.
    top=ranked.iloc[:top_n].index;bottom=ranked.iloc[-top_n:].index
    corr=s.rank().corr(f.rank()) if s.nunique()>1 and f.nunique()>1 else np.nan
    return {"evaluable":len(s),"decile_n":top_n,"rank_spearman":float(corr) if np.isfinite(corr) else None,
        "top_future_median":float(f.loc[top].median()),"bottom_future_median":float(f.loc[bottom].median()),
        "all_future_median":float(f.median()),"top_minus_bottom_median":float(f.loc[top].median()-f.loc[bottom].median()),
        "top_positive_fraction":float((f.loc[top]>0).mean())}
def run(inp,out,bench,cost):
    out.mkdir(parents=True,exist_ok=True)
    if sha(inp/"summary.csv")!=SUMMARY_HASH or sha(inp/"monthly.csv")!=MONTHLY_HASH:raise ValueError("PINNED_BATCH02_HASH_MISMATCH")
    s=pd.read_csv(inp/"summary.csv");m=pd.read_csv(inp/"monthly.csv")
    assert len(s)==2016 and s.id.is_unique
    ids=sorted(s.loc[s.cost_bp.eq(cost),"id"])
    assert len(ids)==672
    m=m[m.id.isin(ids)&(m.month<"2026-12")].copy()
    assert not m.duplicated(["id","month"]).any()
    a=m.pivot(index="month",columns="id",values="return").reindex(columns=ids)
    b=m.pivot(index="month",columns="id",values="matched_"+bench).reindex(index=a.index,columns=ids)
    a.index=pd.PeriodIndex(a.index,freq="M");b.index=a.index
    assert a.index.equals(MONTHS) and a.shape==(119,672)
    x=a-b
    assert np.isfinite(x.to_numpy()).all()
    rows=[]
    for name in WINDOWS:
        z=x.loc[window_mask(x.index,name)]
        for i in ids:
            v=z[i]
            rows.append({"id":i,"benchmark":bench,"cost_bp":cost,"window":name,"months":len(v),
                         "mean_monthly_excess":float(v.mean()),"median_monthly_excess":float(v.median()),
                         "positive_month_fraction":float(v.gt(0).mean()),"worst_month_excess":float(v.min()),
                         "scientific_status":"HOLD"})
    ranks=[]
    for year in TEST_YEARS:
        lo=pd.Period(f"{year}-01",freq="M");hi=lo+12
        test=x[(x.index>=lo)&(x.index<hi)]
        for look in LOOKBACK:
            train=x[(x.index>=lo-look)&(x.index<lo)]
            assert len(train)==look and train.index.max()<test.index.min() and len(test)==(11 if year==2026 else 12)
            for method in METRICS:
                ranks.append({"benchmark":bench,"cost_bp":cost,"year":year,"lookback_months":look,"method":method,"train_last_month":str(train.index.max()),"test_first_month":str(test.index.min()),"test_months":len(test),**rank_persistence(train,test,method),"scientific_status":"HOLD"})
    pd.DataFrame(rows).to_csv(out/"windows.csv",index=False,float_format="%.12g")
    pd.DataFrame(ranks).to_csv(out/"ranks.csv",index=False,float_format="%.12g")
    dump(out/"stability_receipt.json",{**POLICY,"benchmark":bench,"cost_bp":cost,"window_cells":len(rows),"rank_cells":len(ranks),"path_count":len(ids),"summary_sha256":SUMMARY_HASH,"monthly_sha256":MONTHLY_HASH,"partial_december_excluded":True,"selection":"rank persistence only, no portfolio path splicing, no independent holdout"})
    print("STABILITY",bench,cost,len(rows),len(ranks),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--benchmark",choices=BENCH,required=True);p.add_argument("--cost",type=int,choices=COSTS,required=True);a=p.parse_args()
    run(a.input,a.out,a.benchmark,a.cost)
