"""Independent aggregate contracts for Batch08; no strategy promotion."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from distribution import MASKS,METHODS,Q,COSTS as CONTROL_COSTS,DRAWS,HORIZONS,YEARS,POLICY,dump,sha
from cross_batch import SOURCES,BLOCKS,BENCH,COSTS,LOOKBACKS,RANKS,TOPS,COHORTS,YEARS as RANK_YEARS,BOOT_DRAWS
PAIRS=dict(zip(BLOCKS,COSTS))
def check(inp,smoke=False):
    a=pd.read_csv(inp/"models.csv");f=pd.read_csv(inp/"folds.csv")
    q=pd.read_csv(inp/"quantiles.csv");r=pd.read_csv(inp/"regimes.csv");c=pd.read_csv(inp/"controls.csv")
    z=json.loads((inp/"adaptive_receipt.json").read_text())
    hs=[4] if smoke else HORIZONS;ys=YEARS[:1] if smoke else YEARS;ms=["base","combined"] if smoke else MASKS
    ids={f"h{h}_{y}y_{k}_{m}" for h in hs for y in ys for k in ms for m in METHODS}
    n=len(ids)
    assert len(a)==n and a.id.is_unique and set(a.id)==ids
    assert len(f)==10*n and set(f.id)==ids and not f.duplicated(["id","year"]).any()
    assert f.groupby("id").year.apply(lambda x:set(x)==set(range(2017,2027))).all()
    assert (pd.to_datetime(f.train_last_exit)<pd.to_datetime(f.year.astype(str)+"-01-01")-pd.DateOffset(years=1)).all()
    assert (pd.to_datetime(f.calibration_last_exit)<pd.to_datetime(f.test_first_signal)).all()
    assert (f.inference>=f.evaluated).all()
    ix=a.set_index("id").sort_index()
    assert f.groupby("id").evaluated.sum().sort_index().equals(ix.n)
    assert np.allclose((f.evaluated*f.mse).groupby(f.id).sum().sort_index()/ix.n,ix.mse,rtol=1e-8,atol=1e-12)
    assert len(q)==5*n and set(q.id)==ids and not q.duplicated(["id","quantile"]).any()
    assert q.groupby("id")["quantile"].apply(lambda x:set(x)==set(Q)).all()
    assert (q.pinball>=0).all() and q.observed_cdf.between(0,1).all()
    assert q.groupby("id").apply(lambda g:g.sort_values("quantile").observed_cdf.is_monotonic_increasing,include_groups=False).all()
    assert len(r)==2*n and set(r.id)==ids and not r.duplicated(["id","regime"]).any()
    assert r.groupby("id").n.sum().sort_index().equals(ix.n)
    for v in (a,r):
        assert v.coverage90.between(0,1).all() and v.coverage50.between(0,1).all()
        assert (v.coverage90>=v.coverage50).all() and (v.width90>=v.width50).all()
    assert len(c)==2*n and set(c.id)==ids and not c.duplicated(["id","cost_bp"]).any()
    assert c.groupby("id").cost_bp.apply(lambda x:set(x)==set(CONTROL_COSTS)).all()
    assert c.fraction_random_at_least_observed.between(0,1).all()
    assert (c.selected<=3*c.anchors).all() and c.draws.eq(DRAWS).all()
    assert np.allclose(c.observed_mean-c.random_mean,c.observed_minus_random_mean,atol=1e-10)
    assert (c.random_p05<=c.random_p95).all()
    assert z["counts"]=={"models":len(a),"folds":len(f),"quantiles":len(q),"regimes":len(r),"controls":len(c)}
    assert len(z["hmm_refits"])==len(hs)
    for h in z["hmm_refits"]:
        assert len(h["annual_refits"])==15
        assert all(t["train_end"]<t["test_start"] for t in h["annual_refits"])
    assert a.groupby("horizon").n.nunique().eq(1).all()
    return a,f,q,r,c,z

def cross_check(path,bench,block):
    p=pd.read_csv(path/"joint.csv");d=pd.read_csv(path/"dynamic.csv")
    r=json.loads((path/"cross_receipt.json").read_text())
    assert len(p)==5472 and p.id.is_unique and p.groupby("batch").size().to_dict()=={"b02":2016,"b06":3456}
    assert set(p.benchmark)=={bench} and set(p.block_months)=={block}
    v=p.evaluable
    assert p.loc[v,"p_max_adjusted"].between(0,1).all() and p.loc[v,"p_unadjusted"].between(0,1).all()
    assert (p.loc[v,"p_max_adjusted"]>=p.loc[v,"p_unadjusted"]-1e-10).all()
    assert p.loc[~v,"p_max_adjusted"].isna().all()
    assert r["sources"]=={k:list(v) for k,v in SOURCES.items()} and r["draws"]==BOOT_DRAWS
    assert r["benchmark"]==bench and r["block_months"]==block and r["dynamic_cost_bp"]==PAIRS[block]
    key=["cohort","year","lookback_months","method","top"]
    expected={(k,y,l,m,t) for k in COHORTS for y in RANK_YEARS for l in LOOKBACKS for m in RANKS for t in TOPS}
    assert len(d)==252 and not d.duplicated(key).any() and set(map(tuple,d[key].to_numpy()))==expected
    assert set(d.benchmark)=={bench} and set(d.cost_bp)=={PAIRS[block]} and d.selected.eq(d.top).all()
    assert (d.train_last<d.test_first).all() and d.selected_positive_fraction.between(0,1).all()
    return p,d

def aggregate(inp,cross,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    a,f,q,r,c,z=check(inp)
    paths=[];dyn=[]
    for b in BENCH:
        for block in BLOCKS:
            p,d=cross_check(cross/f"adaptive-cross-{b}-{block}",b,block)
            paths.append(p);dyn.append(d)
    p=pd.concat(paths,ignore_index=True);d=pd.concat(dyn,ignore_index=True)
    assert len(p)==32832 and p.id.nunique()==5472 and not p.duplicated(["id","benchmark","block_months"]).any()
    assert p.groupby("id").size().eq(6).all()
    assert len(d)==1512 and not d.duplicated(["benchmark","cost_bp","cohort","year","lookback_months","method","top"]).any()
    assert sha(prior)=="be6cae758f707a982e35c333f9209d481947ca8832d512a85a026a5b24a07b8b"
    receipt=json.loads(prior.read_text());assert receipt["scientific_acceptance"]=="HOLD" and receipt["portfolios"]==3456
    robust=p.assign(passed=p.evaluable&p.p_max_adjusted.lt(.05)).groupby("id").passed.all()
    p.to_csv(out/"cross_batch_joint.csv",index=False);d.to_csv(out/"dynamic_rank.csv",index=False)
    a.to_csv(out/"model_summary.csv",index=False);q.to_csv(out/"quantiles.csv",index=False);c.to_csv(out/"negative_controls.csv",index=False)
    dump(out/"final_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","models":len(a),"folds":len(f),"quantile_cells":len(q),"regime_cells":len(r),"control_cells":len(c),"random_draws_per_control":DRAWS,"positive_mse_skill_models":int(a.mse_skill.gt(0).sum()),"controls_above_random_mean":int(c.observed_minus_random_mean.gt(0).sum()),"controls_above_random_p95":int(c.observed_mean.gt(c.random_p95).sum()),"joint_cells":len(p),"dynamic_rank_cells":len(d),"dynamic_rank_positive_difference":int(d.future_selected_minus_all.gt(0).sum()),"robust_all_six_adjusted_005":int(robust.sum()),"source_manifest_sha256":z["input_manifest_sha256"],"prior_receipt_sha256":sha(prior),"separate_vendor_snapshots":True,"independent_stock_closes_certified":0,"prospective_evidence_verified":0,"raw_predictions_published":False})
    print("ADAPTIVE_VALIDATED",len(a),len(p),len(d),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();s=p.add_subparsers(dest="action",required=True)
    a=s.add_parser("check");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--smoke",action="store_true");a.add_argument("--cross",type=pathlib.Path)
    a=s.add_parser("aggregate")
    for k in ("input","cross","prior","out"):a.add_argument("--"+k,type=pathlib.Path,required=True)
    v=p.parse_args()
    if v.action=="check":
        z=check(v.input,v.smoke)
        if v.cross:cross_check(v.cross,"spy",3)
        print("ADAPTIVE_GRID_PASS",len(z[0]),flush=True)
    else:aggregate(v.input,v.cross,v.prior,v.out)
