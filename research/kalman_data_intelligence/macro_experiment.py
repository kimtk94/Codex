"""Treasury rate-feature incremental test, explicitly retrospective archive sensitivity."""
import argparse,concurrent.futures,json,pathlib,sys
import numpy as np
import pandas as pd
from ablation import st,paired,load,sha,dump,POLICY,HORIZONS,MODELS,FULL
RATE_COLS=["m3","y2","y10","slope_10_2","slope_10_3m","delta_y10_20"]
TRAIN=(3,5)
MASKS={"base_treasury_matched":FULL,"with_treasury":FULL+RATE_COLS}

def merge_rates(panel,rates):
    a=rates.copy();a["rate_date"]=pd.to_datetime(a.pop("date")).dt.normalize()
    a=a.sort_values("rate_date")
    if a.rate_date.duplicated().any():raise ValueError("DUPLICATE_RATE_DATE")
    a["slope_10_2"]=a.y10-a.y2;a["slope_10_3m"]=a.y10-a.m3
    a["delta_y10_20"]=a.y10.diff(20)
    x=pd.merge_asof(panel.sort_values("signal_date"),a[["rate_date"]+RATE_COLS],left_on="signal_date",right_on="rate_date",direction="backward",allow_exact_matches=False,tolerance=pd.Timedelta(days=7))
    x=x.dropna(subset=RATE_COLS).sort_values(["signal_date","symbol"]).reset_index(drop=True)
    assert (x.rate_date<x.signal_date).all()
    return x

def run_h(data,rates,out,h,smoke=False):
    b,m=load(data)
    p=st.panel(b,h)
    p=merge_rates(p,rates)
    st.FAMILY_COLS.update(MASKS)
    rows=[];folds=[]
    for model in MODELS[:1] if smoke else MODELS:
        for years in TRAIN[:1] if smoke else TRAIN:
            base=None
            for mask in MASKS:
                q,fs=st.fit_predict(p,h,mask,model,years)
                if base is None:base=q
                ident=f"h{h}_{model}_{years}y_{mask}"
                key={"id":ident,"horizon":h,"model":model,"years":years,"mask":mask}
                d,_=st.diag(q);rows.append({**key,**d,**paired(q,base)})
                for f in fs:
                    y=f["year"];folds.append({**key,**f,**paired(q[q.signal_date.dt.year==y],base[base.signal_date.dt.year==y])})
                print("RATE_MODEL",ident,len(q),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for n,r in [("models",rows),("folds",folds)]:pd.DataFrame(r).to_csv(dest/(n+".csv"),index=False,float_format="%.12g")
    return h

def run(data,treasury,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    tr=json.loads((treasury/"treasury_receipt.json").read_text())
    ok={r["year"] for r in tr["year_reports"] if r["state"]=="FORMAT_PASS"}
    if not set(range(2011,2027)).issubset(ok):
        dump(out/"macro_receipt.json",{**POLICY,"state":"SOURCE_COVERAGE_HOLD","models":0,"folds":0,"required_years":list(range(2011,2027)),"available_years":sorted(ok),"vintage_certified":False})
        print("RATE_MODELS_HOLD",sorted(ok),flush=True);return
    if sha(treasury/"rates.csv")!=tr["rates_sha256"]:raise ValueError("RATES_HASH")
    r=pd.read_csv(treasury/"rates.csv",parse_dates=["date"])
    if smoke:hs=[run_h(data,r,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_h,data,r,out,h) for h in HORIZONS]):hs.append(f.result())
    for name in ("models","folds"):
        a=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        a.to_csv(out/(name+".csv"),index=False,float_format="%.12g")
    n=len(pd.read_csv(out/"models.csv"));assert n==(2 if smoke else 32)
    dump(out/"macro_receipt.json",{**POLICY,"state":"EXPLORATORY_ARCHIVE_SENSITIVITY_HOLD","models":n,"folds":n*10,"rates_sha256":tr["rates_sha256"],"input_manifest_sha256":sha(data/"data_manifest.json"),"vintage_certified":False,"raw_predictions_published":False,"availability":"strict prior calendar-day observation, maximum 7 days old, not a verified release timestamp"})
    print("RATE_MODELS_COMPLETE",n,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--treasury",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args();run(a.data,a.treasury,a.out,a.workers,a.smoke)
