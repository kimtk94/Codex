"""Matched-support feature ablation and causal eligibility sensitivity; no live signals."""
import argparse,concurrent.futures,json,pathlib,sys
import numpy as np
import pandas as pd
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_strategy"))
import strategy_batch as st
from strategy_batch import load,sha,dump,POLICY,SYMBOLS,HORIZONS,YEARS,COSTS
GROUPS={
"returns":["r1","r5","r20","r60"],
"technical":["gap20","gap200","vol20","z20"],
"kalman":["kalman"],
"base_context":["spy_r20_lag","vix_lag"],
"regime":st.REGIME_COLS,
"cross_asset":st.ASSET_COLS,
"cross_section":st.CROSS_COLS}
FULL=list(st.ALL_COLS)
assert len(FULL)==len(set(FULL)) and set(FULL)==set(c for v in GROUPS.values() for c in v)
MASKS={"full":FULL,"price_only":GROUPS["returns"]+GROUPS["technical"]+GROUPS["kalman"]}
MASKS.update({"drop_"+k:[c for c in FULL if c not in v] for k,v in GROUPS.items()})
MODELS=("logistic","ridge")
COHORTS=("vendor_available","seasoned_252","seasoned_liquid","seasoned_liquid_ex_shadow")
SHADOW={"QLD","COIN","MSTR"}
THRESHOLD=.55
LIQUIDITY=20_000_000
KEY=["signal_date","symbol"]
def availability(b):
    rows=[]
    for s in SYMBOLS:
        x=b[s]
        age=x.adj_close.notna().cumsum()
        dollar=(x.close*x.volume).where(x.volume>0)
        adv=dollar.rolling(20,min_periods=20).median()
        rows.append(pd.DataFrame({"signal_date":x.index,"symbol":s,"seasoned":age.ge(252).to_numpy(),"liquid":adv.ge(LIQUIDITY).to_numpy(),"nonshadow":s not in SHADOW}))
    z=pd.concat(rows,ignore_index=True)
    assert not z.duplicated(KEY).any()
    return z

def cohorts(pr,a):
    q=pr.merge(a,on=KEY,how="left",validate="one_to_one")
    if q[["seasoned","liquid","nonshadow"]].isna().any().any():raise ValueError("UNMATCHED_ELIGIBILITY")
    return {"vendor_available":q,"seasoned_252":q[q.seasoned],"seasoned_liquid":q[q.seasoned&q.liquid],"seasoned_liquid_ex_shadow":q[q.seasoned&q.liquid&q.nonshadow]}

def align(p,base):
    a=p.set_index(KEY).sort_index();b=base.set_index(KEY).sort_index()
    assert a.index.equals(b.index)
    np.testing.assert_array_equal(a.target,b.target)
    return a,b

def paired(p,base):
    a,b=align(p,base)
    err=(a.p-a.target)**2-(b.p-b.target)**2
    daily=err.groupby(level="signal_date").mean()
    return {"delta_brier":float(err.mean()),"equal_day_delta_brier":float(daily.mean()),"days":len(daily),"n":len(err)}

def run_h(data,out,h,smoke=False):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    a=availability(b);p=st.panel(b,h)
    st.FAMILY_COLS.update(MASKS)
    rows=[];folds=[];regimes=[];sens=[];annual=[]
    for model in MODELS[:1] if smoke else MODELS:
        for years in YEARS[:1] if smoke else YEARS:
            base=None
            for mask in ["full","drop_kalman"] if smoke else MASKS:
                q,fs=st.fit_predict(p,h,mask,model,years)
                if mask=="full":base=q
                assert base is not None
                ident=f"h{h}_{model}_{years}y_{mask}"
                key={"id":ident,"horizon":h,"model":model,"years":years,"mask":mask,"features":len(MASKS[mask])}
                stats,_=st.diag(q);rows.append({**key,**stats,**paired(q,base)})
                for f in fs:
                    yy=f["year"]
                    v=q[q.signal_date.dt.year==yy];w=base[base.signal_date.dt.year==yy]
                    folds.append({**key,**f,**paired(v,w)})
                for regime,v in q.groupby("regime"):
                    w=base[base.regime==regime]
                    regimes.append({**key,"regime":regime,**paired(v,w)})
                if mask=="full":
                    for cohort,v in cohorts(q,a).items():
                        for cost in COSTS:
                            record={**key,"cohort":cohort,"cost_bp":cost,"threshold":THRESHOLD,"candidate_rows":len(v),**st.selection(v,THRESHOLD,cost)}
                            sens.append(record)
                            for year,x in v.groupby(v.signal_date.dt.year):
                                annual.append({**key,"cohort":cohort,"cost_bp":cost,"year":int(year),"candidate_rows":len(x),**st.selection(x,THRESHOLD,cost)})
                print("ABLATION",ident,len(q),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,v in [("models",rows),("folds",folds),("regimes",regimes),("cohorts",sens),("cohort_annual",annual)]:pd.DataFrame(v).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    return h

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    if smoke:hs=[run_h(data,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            for f in concurrent.futures.as_completed([pool.submit(run_h,data,out,h) for h in HORIZONS]):hs.append(f.result())
    counts={}
    for name in ("models","folds","regimes","cohorts","cohort_annual"):
        x=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        x.to_csv(out/(name+".csv"),index=False,float_format="%.12g");counts[name]=len(x)
    assert counts["models"]==(2 if smoke else 144)
    dump(out/"ablation_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","counts":counts,"mask_count":len(MASKS),"input_manifest_sha256":sha(data/"data_manifest.json"),"eligibility":"fixed selected universe only; observed listing age proxy, historical delisted names absent","excluded_identity":["IONQ"],"raw_predictions_published":False})
    print("ABLATION_COMPLETE",counts,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args();run(a.data,a.out,a.workers,a.smoke)
