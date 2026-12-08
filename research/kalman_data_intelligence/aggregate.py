"""Read-only provenance diagnostics and cross-batch candidate scorecard."""
import argparse,json,pathlib,sys
import numpy as np
import pandas as pd
from ablation import load,sha,dump,POLICY,MASKS,MODELS,COHORTS,HORIZONS,YEARS,COSTS
from macro_experiment import TRAIN,MASKS as RATE_MASKS

def independent(data,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    b,m=load(data)
    ref=json.loads(prior.read_text(encoding="utf-8-sig"))
    before={r["symbol"]:r.get("sha256") for r in ref["symbols"]}
    after={r["symbol"]:r.get("sha256") for r in m["symbols"]}
    assert len(after)==26 and set(before)==set(after)
    rows=[]
    for s in sorted(after):
        d=b[s].adj_close
        rows.append({"symbol":s,"observed_vendor_start":str(d.first_valid_index().date()),"observed_vendor_end":str(d.last_valid_index().date()),"observations":int(d.notna().sum()),"byte_identical_to_batch04":bool(after[s] and after[s]==before[s]),"listing_identity_certified":False,"independent_close_certified":False})
    compare={"state":"SOURCE_UNAVAILABLE_HOLD","pairs":0}
    f=data/"cboe_vix.csv"
    if f.exists():
        c=pd.read_csv(f);c["date"]=pd.to_datetime(c.DATE,format="%m/%d/%Y")
        c=c.set_index("date").CLOSE
        y=b["^VIX"].close
        if c.index.duplicated().any():raise ValueError("CBOE_DUPLICATES")
        d=(y-c.reindex(y.index)).abs().dropna()
        compare={"state":"OFFICIAL_VIX_COMPARISON_ONLY","pairs":len(d),"within_0_05":int((d<=.05).sum()),"gt_0_05":int((d>.05).sum()),"mean_abs_difference":float(d.mean()) if len(d) else None,"maximum_abs_difference":float(d.max()) if len(d) else None,"annual":[{"year":int(k),"pairs":len(v),"gt_0_05":int((v>.05).sum())} for k,v in d.groupby(d.index.year)]}
    dump(out/"independent_receipt.json",{**POLICY,"state":"PRICE_SOURCE_HOLD","symbols":rows,"source_symbols":len(rows),"identical_files":sum(r["byte_identical_to_batch04"] for r in rows),"independent_stock_closes_certified":0,"independent_vix":compare,"input_manifest_sha256":sha(data/"data_manifest.json"),"prior_manifest_sha256":sha(prior),"dynamic_universe_certified":False,"limits":"vendor-observed start is not listing date; differing hashes are not proof of price revisions; Cboe VIX not stock close certification"})
    print("INDEPENDENT_AUDIT",len(rows),compare["pairs"],flush=True)

def assert_fold_grid(models,folds,expected,mask_col="mask"):
    assert len(models)==len(expected) and set(models.id)==expected and models.id.is_unique
    assert len(folds)==len(expected)*10 and set(folds.id)==expected and not folds.duplicated(["id","year"]).any()
    assert folds.groupby("id").year.apply(lambda x:set(x)==set(range(2017,2027))).all()
    assert (pd.to_datetime(folds.train_last_exit)<pd.to_datetime(folds.year.astype(str)+"-01-01")-pd.DateOffset(years=1)).all()
    assert (pd.to_datetime(folds.calibration_last_exit)<pd.to_datetime(folds.test_first_signal)).all()
    assert np.isfinite(models[["brier","auc","delta_brier","equal_day_delta_brier"]]).all().all()

def aggregate(feature,treasury,pit,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    ab=feature/"ablation";ma=feature/"macro"
    ar=json.loads((ab/"ablation_receipt.json").read_text());mr=json.loads((ma/"macro_receipt.json").read_text())
    tr=json.loads((treasury/"treasury_receipt.json").read_text());pr=json.loads((pit/"pit_receipt.json").read_text())
    ir=json.loads((feature/"independent_receipt.json").read_text())
    model=pd.read_csv(ab/"models.csv");fold=pd.read_csv(ab/"folds.csv");reg=pd.read_csv(ab/"regimes.csv")
    co=pd.read_csv(ab/"cohorts.csv");ca=pd.read_csv(ab/"cohort_annual.csv")
    expected={f"h{h}_{m}_{y}y_{k}" for h in HORIZONS for m in MODELS for y in YEARS for k in MASKS}
    assert_fold_grid(model,fold,expected)
    assert len(reg)==432 and not reg.duplicated(["id","regime"]).any() and set(reg.id)==expected
    assert len(co)==192 and len(ca)==1920 and not co.duplicated(["id","cohort","cost_bp"]).any() and not ca.duplicated(["id","cohort","cost_bp","year"]).any()
    assert co.groupby(["id"]).apply(lambda g:set(zip(g.cohort,g.cost_bp))==set((k,c) for k in COHORTS for c in COSTS),include_groups=False).all()
    piv=co.pivot(index=["id","cost_bp"],columns="cohort",values="candidate_rows")
    assert all((piv[x]>=piv[y]).all() for x,y in zip(COHORTS,COHORTS[1:]))
    assert (model.loc[model["mask"]=="full","delta_brier"].abs()<1e-12).all()
    assert model.groupby(["model","years","horizon"]).n.nunique().eq(1).all()
    assert ir["input_manifest_sha256"]==ar["input_manifest_sha256"] and ir["source_symbols"]==26
    assert ir["prior_manifest_sha256"]=="bc39321ca146b2d3c41cdc1d0d2f552304affbcec5d323ad63f2346b3bbcd53c"
    assert ir["independent_stock_closes_certified"]==0
    assert tr["years_requested"]==list(range(2010,2027)) and len(tr["year_reports"])==17
    assert pr["candidate_issuers"]==15 and pr["point_in_time_certified"]==0
    nmacro=mr["models"]
    if nmacro:
        m=pd.read_csv(ma/"models.csv");f=pd.read_csv(ma/"folds.csv")
        ex={f"h{h}_{mod}_{y}y_{k}" for h in HORIZONS for mod in MODELS for y in TRAIN for k in RATE_MASKS}
        assert_fold_grid(m,f,ex)
        assert nmacro==32 and mr["folds"]==320 and mr["input_manifest_sha256"]==ar["input_manifest_sha256"] and mr["rates_sha256"]==tr["rates_sha256"]
        m.to_csv(out/"treasury_model_summary.csv",index=False)
        rate_better=int(((m["mask"]=="with_treasury")&(m.delta_brier<0)).sum())
    else:
        assert mr["state"]=="SOURCE_COVERAGE_HOLD"
        rate_better=0
    # Read immutable prior validation receipts only; do not convert their HOLD into approval.
    names={"batch01":"batch_receipt.json","batch02":"final_receipt.json","batch03":"final_receipt.json","batch04":"final_receipt.json"}
    records={}
    for name,file in names.items():
        p=prior/name/file
        r=json.loads(p.read_text());assert r["scientific_acceptance"]=="HOLD"
        records[name]={"receipt_sha256":sha(p),"state":r.get("state",r.get("status"))}
        if name=="batch01":assert r["actual_cost_cells"]==96;records[name]["cells"]=96
        if name=="batch02":assert r["portfolio_cases"]==2016 and r["stress_cells"]==6048;records[name].update(cells=2016,stress=6048)
        if name=="batch03":assert r["model_cells"]==128 and r["multiple_testing_cells"]==12096;records[name].update(models=128,multiplicity=12096)
        if name=="batch04":assert r["execution_cases"]==3402 and r["ambiguity_cells"]==1458;records[name].update(cells=3402,ambiguity=1458)
    model.groupby("mask").agg(models=("id","size"),median_delta_brier=("delta_brier","median"),improved=("delta_brier",lambda x:int((x<0).sum()))).reset_index().to_csv(out/"ablation_summary.csv",index=False)
    co.to_csv(out/"cohort_summary.csv",index=False)
    report={**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","ablation_models":len(model),"ablation_folds":len(fold),"regime_rows":len(reg),"cohort_cells":len(co),"cohort_annual_rows":len(ca),"treasury_models":nmacro,"treasury_folds":mr["folds"],"treasury_augmented_models_improved":rate_better,"treasury_years_pass":tr["years_pass"],"treasury_observations":tr["rows"],"sec_issuers_audited":pr["candidate_issuers"],"sec_issuers_parsed":pr["parsed_issuers"],"sec_annual_records":pr["annual_records"],"point_in_time_certified":0,"independent_stock_closes_certified":0,"vix_pairs":ir["independent_vix"]["pairs"],"prospective_evidence_verified":0,"forward_contract_only":True,"integrated_allocation_not_implemented":True,"prior_batches":records,"raw_predictions_published":False}
    dump(out/"final_receipt.json",report)
    print("BATCH05_VALIDATED",len(model),len(co),nmacro,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="action",required=True)
    a=sub.add_parser("independent");a.add_argument("--data",type=pathlib.Path,required=True);a.add_argument("--prior",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,required=True)
    b=sub.add_parser("aggregate")
    for name in ("feature","treasury","pit","prior","out"):b.add_argument("--"+name,type=pathlib.Path,required=True)
    a=p.parse_args()
    if a.action=="independent":independent(a.data,a.prior,a.out)
    else:aggregate(a.feature,a.treasury,a.pit,a.prior,a.out)
