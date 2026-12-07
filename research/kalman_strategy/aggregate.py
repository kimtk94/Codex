"""Exact output-grid verification and cautious aggregate reporting."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from strategy_batch import HORIZONS,FAMILIES,MODELS,YEARS,THRESHOLDS,COSTS,POLICY,dump,sha
from multiplicity import BLOCKS,BENCH,DRAWS

def run(strategy,multiple,sources,out):
    out.mkdir(parents=True,exist_ok=True)
    receipt=json.loads((strategy/"strategy_receipt.json").read_text())
    expected={f"h{h}_{f}_{m}_{y}y" for h in HORIZONS for f in FAMILIES for m in MODELS for y in YEARS}
    models=pd.read_csv(strategy/"models.csv");folds=pd.read_csv(strategy/"folds.csv")
    sel=pd.read_csv(strategy/"selection.csv");rel=pd.read_csv(strategy/"reliability.csv");reg=pd.read_csv(strategy/"regimes.csv")
    assert len(models)==128 and set(models.id)==expected and not models.id.duplicated().any()
    assert len(folds)==1280 and set(folds.id)==expected and not folds.duplicated(["id","year"]).any() and folds.groupby("id").year.apply(lambda x:set(x)==set(range(2017,2027))).all()
    assert (pd.to_datetime(folds.train_last_exit)<pd.to_datetime(folds.year.astype(str)+"-01-01")-pd.DateOffset(years=1)).all()
    assert (pd.to_datetime(folds.calibration_last_exit)<pd.to_datetime(folds.test_first_signal)).all()
    assert len(sel)==1152 and set(sel.id)==expected and not sel.duplicated(["id","threshold","cost_bp"]).any()
    assert sel.groupby("id").apply(lambda x:set(zip(x.threshold,x.cost_bp))==set((t,c) for t in THRESHOLDS for c in COSTS),include_groups=False).all()
    assert len(rel)==1280 and set(rel.id)==expected and not rel.duplicated(["id","bin"]).any()
    assert rel.groupby("id").bin.apply(lambda x:set(x)==set(range(10))).all()
    assert set(reg.id)==expected and not reg.duplicated(["id","regime"]).any()
    m=models.set_index("id").sort_index()
    for a,col in [(folds,"test"),(rel,"n"),(reg,"n")]:assert (a.groupby("id")[col].sum().sort_index()==m.n).all()
    assert models[["brier","baseline_brier","auc","ece","log_loss"]].notna().all().all()
    assert models[["brier","baseline_brier","auc","ece"]].apply(lambda x:x.between(0,1)).all().all()
    assert rel.loc[rel.n.gt(0),["predicted","observed"]].notna().all().all()
    records=[];multiple_receipts=[]
    for bench in BENCH:
        for block in BLOCKS:
            p=multiple/f"multiple-{bench}-{block}"
            r=json.loads((p/"multiplicity_receipt.json").read_text())
            a=pd.read_csv(p/"multiplicity.csv")
            assert len(a)==2016 and a.id.nunique()==2016 and set(a.benchmark)=={bench} and set(a.block_months)=={block}
            assert r["rows"]==len(a) and r["benchmark"]==bench and r["block_months"]==block
            valid=a.evaluable
            assert a.loc[valid,"p_max_adjusted"].between(0,1).all() and a.loc[valid,"p_unadjusted"].between(0,1).all()
            assert (a.loc[valid,"p_max_adjusted"]>=a.loc[valid,"p_unadjusted"]-1e-10).all()
            assert a.loc[~valid,"p_max_adjusted"].isna().all()
            records.append(a);multiple_receipts.append(r)
    assert len({r["summary_sha256"] for r in multiple_receipts})==1 and len({r["monthly_sha256"] for r in multiple_receipts})==1
    assert len({tuple(sorted(a.id)) for a in records})==1
    all_multi=pd.concat(records,ignore_index=True)
    assert len(all_multi)==12096 and not all_multi.duplicated(["id","benchmark","block_months"]).any()
    all_multi.to_csv(out/"multiplicity_all.csv",index=False)
    robust=all_multi.assign(pass_all=all_multi.evaluable&all_multi.p_max_adjusted.lt(.05)).groupby("id").pass_all.all()
    audit=json.loads((sources/"source_receipt.json").read_text())
    assert audit["source_count"]==15 and audit["point_in_time_qualified"]==0 and len(audit["rows"])==15
    family=models.groupby(["horizon","family","model"]).agg(models=("id","size"),median_auc=("auc","median"),median_brier_skill=("brier_skill","median"),median_ece=("ece","median")).reset_index()
    family.to_csv(out/"family_summary.csv",index=False)
    report={**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","model_cells":len(models),"year_folds":len(folds),"selection_cells":len(sel),"reliability_bins":len(rel),"regime_rows":len(reg),"model_brier_skill_positive":int((models.brier_skill>0).sum()),"multiple_testing_cells":len(all_multi),"bootstrap_draws_per_cell":DRAWS,"joint_families":6,"robust_all_six_adjusted_005":int(robust.sum()),"source_format_pass":audit["format_pass"],"source_count":audit["source_count"],"source_pit_qualified":0,"strategy_input_manifest_sha256":receipt["data_manifest_sha256"],"batch02_summary_sha256":multiple_receipts[0]["summary_sha256"],"model_results_sha256":sha(strategy/"models.csv"),"raw_predictions_published":False}
    dump(out/"final_receipt.json",report)
    print("BATCH03_VALIDATED",len(models),len(sel),len(all_multi),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--strategy",type=pathlib.Path,required=True);p.add_argument("--multiple",type=pathlib.Path,required=True);p.add_argument("--sources",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args();run(a.strategy,a.multiple,a.sources,a.out)
