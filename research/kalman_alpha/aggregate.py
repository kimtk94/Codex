"""Validate all research grids and build aggregate evidence without strategy approval."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from alpha import GRID,TOP,COSTS,POLICY,dump,sha
from stability import BENCH,WINDOWS,LOOKBACK,METRICS,TEST_YEARS,MONTHS,window_mask,SUMMARY_HASH,MONTHLY_HASH

def check_alpha(inp,smoke=False):
    a=pd.read_csv(inp/"models.csv");f=pd.read_csv(inp/"folds.csv")
    s=pd.read_csv(inp/"selection.csv");y=pd.read_csv(inp/"annual.csv")
    r=json.loads((inp/"alpha_receipt.json").read_text())
    grid=GRID if not smoke else [(4,"spy","ridge",3,"price_only"),(4,"beta_spy","hist_gradient",3,"price_only")]
    expected={f"h{h}_{t}_{m}_{n}y_{k}" for h,t,m,n,k in grid};n=len(expected)
    assert len(a)==n and a.id.is_unique and set(a.id)==expected
    assert len(f)==10*n and set(f.id)==expected and not f.duplicated(["id","year"]).any()
    assert f.groupby("id").year.apply(lambda z:set(z)==set(range(2017,2027))).all()
    assert (pd.to_datetime(f.train_last_exit)<pd.to_datetime(f.year.astype(str)+"-01-01")-pd.DateOffset(years=1)).all()
    assert (pd.to_datetime(f.calibration_last_exit)<pd.to_datetime(f.test_first_signal)).all()
    assert (f.inference>=f.evaluated).all() and (f.evaluated>0).all()
    idx=a.set_index("id").sort_index()
    assert f.groupby("id").evaluated.sum().sort_index().equals(idx.n)
    mse=(f.evaluated*f.mse).groupby(f.id).sum().sort_index()/idx.n
    assert np.allclose(mse,idx.mse,rtol=1e-8,atol=1e-12)
    assert a.direction_accuracy.between(0,1).all()
    assert a.mean_daily_rank_ic.dropna().between(-1,1).all()
    key=["id","top","cost_bp"]
    assert len(s)==9*n and set(s.id)==expected and not s.duplicated(key).any()
    assert s.groupby("id").apply(lambda z:set(zip(z.top,z.cost_bp))==set((k,c) for k in TOP for c in COSTS),include_groups=False).all()
    assert len(y)==90*n and set(y.id)==expected and not y.duplicated(key+["year"]).any()
    assert y.groupby(key).year.apply(lambda z:set(z)==set(range(2017,2027))).all()
    assert (s.selected<=s.anchors*s.top).all() and s.slot_fill.between(0,1).all()
    assert np.allclose(s.slot_fill,s.selected/(s.anchors*s.top),atol=1e-10)
    i=s.set_index(key).sort_index()
    assert y.groupby(key).selected.sum().sort_index().equals(i.selected)
    assert y.groupby(key).anchors.sum().sort_index().equals(i.anchors)
    for col in ("mean_anchor_relative_net","mean_anchor_stock_net"):
        comp=(y.anchors*y[col]).groupby([y[k] for k in key]).sum().sort_index()/i.anchors
        assert np.allclose(comp,i[col],rtol=1e-8,atol=1e-12)
    cost=s.pivot(index=["id","top"],columns="cost_bp",values="selected")
    assert ((cost[20]>=cost[40])&(cost[40]>=cost[80])).all()
    assert r["counts"]=={"models":n,"folds":n*10,"selection":n*9,"annual":n*90}
    assert (a.scientific_status=="HOLD").all()
    return a,f,s,y,r

def check_stability(path,bench,cost):
    w=pd.read_csv(path/"windows.csv");r=pd.read_csv(path/"ranks.csv")
    j=json.loads((path/"stability_receipt.json").read_text())
    assert len(w)==9408 and w.id.nunique()==672 and not w.duplicated(["id","window"]).any()
    assert w.groupby("id").window.apply(lambda z:set(z)==set(WINDOWS)).all()
    assert all(w.loc[w.window.eq(x),"months"].eq(int(window_mask(MONTHS,x).sum())).all() for x in WINDOWS)
    assert len(r)==28 and not r.duplicated(["year","lookback_months","method"]).any()
    assert set(zip(r.year,r.lookback_months,r.method))==set((y,l,m) for y in TEST_YEARS for l in LOOKBACK for m in METRICS)
    assert (r.train_last_month<r.test_first_month).all()
    assert r.rank_spearman.dropna().between(-1-1e-10,1+1e-10).all()
    for x in (w,r):
        assert set(x.benchmark)=={bench} and set(x.cost_bp)=={cost} and (x.scientific_status=="HOLD").all()
    assert j["summary_sha256"]==SUMMARY_HASH and j["monthly_sha256"]==MONTHLY_HASH
    return w,r

def aggregate(alpha,stability,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    a,f,s,y,receipt=check_alpha(alpha)
    windows=[];ranks=[]
    for b in BENCH:
        for c in COSTS:
            w,r=check_stability(stability/f"alpha-stability-{b}-{c}",b,c)
            windows.append(w);ranks.append(r)
    w=pd.concat(windows,ignore_index=True);r=pd.concat(ranks,ignore_index=True)
    assert len(w)==56448 and w.id.nunique()==2016 and not w.duplicated(["id","benchmark","cost_bp","window"]).any()
    assert len(r)==168 and not r.duplicated(["benchmark","cost_bp","year","lookback_months","method"]).any()
    assert sha(prior)=="3c1fe57b8d27c004a13f977349956e0757a61a9e6e00ca6b67609232e8edce48"
    p=json.loads(prior.read_text());assert p["scientific_acceptance"]=="HOLD" and p["multiple_testing_cells"]==12096
    robust=w.assign(pos=w.mean_monthly_excess.gt(0)).groupby("id").pos.all()
    w.to_csv(out/"stability_windows.csv",index=False)
    r.to_csv(out/"rank_persistence.csv",index=False)
    a.to_csv(out/"alpha_model_summary.csv",index=False)
    s.to_csv(out/"alpha_selection_summary.csv",index=False)
    report={**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","alpha_models":len(a),"model_folds":len(f),"selection_cells":len(s),"selection_annual_rows":len(y),"positive_mse_skill_models":int(a.mse_skill.gt(0).sum()),"positive_rank_ic_models":int(a.mean_daily_rank_ic.gt(0).sum()),"positive_relative_selection_cells":int(s.mean_anchor_relative_net.gt(0).sum()),"stability_cells":len(w),"rank_persistence_cells":len(r),"rank_positive_cells":int(r.rank_spearman.gt(0).sum()),"positive_all_windows_benchmarks":int(robust.sum()),"prior_strategy_receipt_sha256":sha(prior),"source_manifest_sha256":receipt["input_manifest_sha256"],"independent_stock_closes_certified":0,"prospective_evidence_verified":0,"raw_predictions_published":False}
    dump(out/"final_receipt.json",report)
    print("ALPHA_VALIDATED",len(a),len(w),len(r),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="cmd",required=True)
    c=sub.add_parser("check");c.add_argument("--input",type=pathlib.Path,required=True);c.add_argument("--smoke",action="store_true");c.add_argument("--stability",type=pathlib.Path)
    c=sub.add_parser("aggregate")
    for k in ("alpha","stability","prior","out"):c.add_argument("--"+k,type=pathlib.Path,required=True)
    z=p.parse_args()
    if z.cmd=="check":
        a=check_alpha(z.input,z.smoke)
        if z.stability:check_stability(z.stability,"spy",20)
        print("ALPHA_GRID_PASS",len(a[0]),flush=True)
    else:aggregate(z.alpha,z.stability,z.prior,z.out)
