"""Batch07 alpha diagnostics: relative-return forecasting, not live orders or hedges."""
import argparse,concurrent.futures,pathlib,sys,json
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.preprocessing import StandardScaler
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_integrated"))
import engine as en
from engine import load,sha,dump,POLICY,HORIZONS,SYMBOLS,FAMILIES,YEARS
TARGETS=("spy","qqq","beta_spy")
MODELS=("ridge","hist_gradient")
TOP=(1,3,5)
COSTS=(20,40,80)
GRID=[(h,t,m,y,f) for h in HORIZONS for t in TARGETS for m in MODELS for y in YEARS for f in FAMILIES]
COLS=["signal_date","symbol"]

def labels(b,h):
    a=en.make_panel(b,h)
    sp=b["SPY"].adj_close.pct_change(fill_method=None)
    spy=b["SPY"].adj_close.shift(-h)/b["SPY"].adj_open.shift(-1)-1
    qqq=b["QQQ"].adj_close.shift(-h)/b["QQQ"].adj_open.shift(-1)-1
    a["spy_forward"]=a.signal_date.map(spy);a["qqq_forward"]=a.signal_date.map(qqq)
    bs=[]
    for s in SYMBOLS:
        r=b[s].adj_close.pct_change(fill_method=None)
        # Prior-session-only daily beta, fixed 60-session window; clipped as a research diagnostic.
        beta=(r.rolling(60,min_periods=60).cov(sp)/sp.rolling(60,min_periods=60).var().replace(0,np.nan)).shift(1).clip(-2,4)
        bs.append(pd.DataFrame({"signal_date":beta.index,"symbol":s,"beta":beta.to_numpy()}))
    a=a.merge(pd.concat(bs,ignore_index=True),on=COLS,how="left",validate="one_to_one")
    a=a.dropna(subset=["beta"]).sort_values(COLS).reset_index(drop=True)
    a["spy"]=a.gross-a.spy_forward
    a["qqq"]=a.gross-a.qqq_forward
    a["beta_spy"]=a.gross-a.beta*a.spy_forward
    # Missing future outcomes remain missing; feature support is not selected by labels.
    return a

def splits(p,target,year,years):
    start=pd.Timestamp(f"{year-years}-01-01");cal=pd.Timestamp(f"{year-1}-01-01")
    lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
    t=p[(p.signal_date>=start)&(p.signal_date<cal)&(p.exit_date<cal)&p[target].notna()]
    c=p[(p.signal_date>=cal)&(p.signal_date<lo)&(p.exit_date<lo)&p[target].notna()]
    z=p[(p.signal_date>=lo)&(p.signal_date<hi)]
    if min(len(t),len(c),len(z))<100:raise ValueError("FOLD_SUPPORT_HOLD")
    assert t.exit_date.max()<c.signal_date.min() and c.exit_date.max()<z.signal_date.min()
    return t,c,z

def estimator(m):
    if m=="ridge":return Ridge(alpha=50.)
    if m=="hist_gradient":return HistGradientBoostingRegressor(max_iter=40,max_leaf_nodes=15,learning_rate=.06,l2_regularization=1.,min_samples_leaf=100,early_stopping=False,random_state=20261208)
    raise ValueError(m)

def fit(p,target,method,years,family):
    cols=FAMILIES[family];records=[];folds=[]
    for year in range(2017,2027):
        t,c,z=splits(p,target,year,years)
        scaler=StandardScaler().fit(t[cols])
        x,v,w=[scaler.transform(d[cols]) for d in (t,c,z)]
        est=estimator(method).fit(x,t[target].clip(-.5,.5))
        # Intercept calibration on disjoint, matured preceding-year observations.
        bias=float((c[target]-est.predict(v)).mean())
        forecast=est.predict(w)+bias
        baseline=float(c[target].mean())
        if not np.isfinite(forecast).all():raise ValueError("NONFINITE_FORECAST")
        r=z[["signal_date","symbol","exit_date","gross",target]].rename(columns={target:"actual"}).copy()
        r["forecast"]=forecast;r["baseline"]=baseline
        known=r.actual.notna();ev=r[known]
        records.append(r)
        folds.append({"year":year,"train":len(t),"calibration":len(c),"inference":len(z),"evaluated":len(ev),"train_last_exit":str(t.exit_date.max().date()),"calibration_last_exit":str(c.exit_date.max().date()),"test_first_signal":str(z.signal_date.min().date()),**accuracy(ev)})
    return pd.concat(records,ignore_index=True),folds

def accuracy(a):
    if len(a)==0:raise ValueError("NO_EVALUATION")
    y=a.actual.to_numpy();p=a.forecast.to_numpy();b=a.baseline.to_numpy()
    e=float(np.mean((p-y)**2));base=float(np.mean((b-y)**2))
    return {"n":len(y),"mse":e,"baseline_mse":base,"mse_skill":1-e/base if base>0 else None,"mae":float(np.mean(abs(p-y))),"mean_forecast":float(p.mean()),"mean_actual":float(y.mean()),"direction_accuracy":float(np.mean((p>0)==(y>0)))}

def rank_ic(a):
    r=a[["signal_date","forecast","actual"]].copy()
    for k in ("forecast","actual"):
        v=r.groupby("signal_date")[k].rank(method="average")
        r[k]=v-v.groupby(r.signal_date).transform("mean")
    r["xy"]=r.forecast*r.actual;r["xx"]=r.forecast**2;r["yy"]=r.actual**2
    g=r.groupby("signal_date")[["xy","xx","yy"]].sum()
    d=np.sqrt(g.xx*g.yy);ic=g.xy[d>0]/d[d>0]
    return {"rank_ic_days":len(ic),"mean_daily_rank_ic":float(ic.mean()) if len(ic) else None,"positive_ic_fraction":float((ic>0).mean()) if len(ic) else None}

def select(q,dates,h,k,cost):
    # Fixed anchor schedule, identical across models, no within-horizon overlap.
    anchors=dates[np.arange(len(dates))% (h+1)==0]
    anchors=anchors[anchors<=dates[-h-1]]
    a=q[q.signal_date.isin(anchors)].copy()
    a=a.sort_values(["signal_date","forecast","symbol"],ascending=[True,False,True])
    a=a[a.forecast>cost/10000].copy()
    a=a[a.groupby("signal_date").cumcount()<k]
    if a.actual.isna().any() or a.gross.isna().any():raise ValueError("SELECTED_UNRESOLVED_OUTCOME")
    a["relative_net"]=a.actual-cost/10000
    a["stock_net"]=a.gross-cost/10000
    return a,anchors

def selection_metrics(a,anchors,k):
    # Equal intended slot notional, unused slots zero. A per-anchor arithmetic
    # statistic, NOT a portfolio equity path, hedge or compound return.
    if len(anchors)==0:raise ValueError("NO_ANCHORS")
    relative=a.groupby("signal_date").relative_net.sum().reindex(anchors,fill_value=0)/k
    stock=a.groupby("signal_date").stock_net.sum().reindex(anchors,fill_value=0)/k
    return {"anchors":len(anchors),"selected":len(a),"slot_fill":len(a)/(len(anchors)*k),"mean_anchor_relative_net":float(relative.mean()),"mean_anchor_stock_net":float(stock.mean()),"mean_selected_relative_net":float(a.relative_net.mean()) if len(a) else None,"selected_relative_win":float(a.relative_net.gt(0).mean()) if len(a) else None}

def run_h(data,out,h,smoke=False):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    p=labels(b,h)
    dates=b["SPY"].index;dates=dates[dates>=pd.Timestamp("2017-01-01")]
    ex=[(t,m,y,f) for hh,t,m,y,f in GRID if hh==h]
    if smoke:ex=[("spy","ridge",3,"price_only"),("beta_spy","hist_gradient",3,"price_only")]
    models=[];folds=[];sels=[];annual=[]
    for target,method,years,family in ex:
        q,fs=fit(p,target,method,years,family)
        key={"id":f"h{h}_{target}_{method}_{years}y_{family}","horizon":h,"target":target,"model":method,"years":years,"family":family}
        ev=q[q.actual.notna()]
        models.append({**key,**accuracy(ev),**rank_ic(ev),"inference":len(q),"scientific_status":"HOLD"})
        folds.extend({**key,**v} for v in fs)
        for k in TOP:
            for cost in COSTS:
                a,anchor=select(q,dates,h,k,cost)
                id2={**key,"top":k,"cost_bp":cost}
                sels.append({**id2,**selection_metrics(a,anchor,k)})
                for year in range(2017,2027):
                    ar=anchor[anchor.year==year]
                    annual.append({**id2,"year":year,**selection_metrics(a[a.signal_date.dt.year==year],ar,k)})
        print("ALPHA",key["id"],len(ev),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,r in [("models",models),("folds",folds),("selection",sels),("annual",annual)]:pd.DataFrame(r).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    return h

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    if smoke:hs=[run_h(data,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_h,data,out,h) for h in HORIZONS]):hs.append(f.result())
    counts={}
    for name in ("models","folds","selection","annual"):
        a=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        a.to_csv(out/(name+".csv"),index=False,float_format="%.12g");counts[name]=len(a)
    assert counts["models"]==(2 if smoke else 96)
    dump(out/"alpha_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","counts":counts,"input_manifest_sha256":sha(data/"data_manifest.json"),"raw_predictions_published":False,"relative_target_is_diagnostic_not_hedged_return":True,"excluded_identity":["IONQ"]})
    print("ALPHA_COMPLETE",counts,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args();run(a.data,a.out,a.workers,a.smoke)
