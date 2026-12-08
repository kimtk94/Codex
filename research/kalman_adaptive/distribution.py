"""Adaptive feature and distribution forecasts with matched-count random controls."""
import argparse,concurrent.futures,json,pathlib,sys
import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler
from states import kalman,regime_features
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_alpha"))
import alpha as al
from alpha import load,sha,dump,POLICY,HORIZONS,SYMBOLS,YEARS
BASE=list(al.FAMILIES["price_only"])
MASKS={"base":BASE,"adaptive":BASE+["ak_slope","ak_innovation"],
       "hmm":BASE+["hmm_stress"],"combined":BASE+["ak_slope","ak_innovation","hmm_stress"]}
METHODS=("ridge","hist_gradient","ensemble")
Q=np.array([.05,.25,.50,.75,.95])
COSTS=(20,80)
DRAWS=200
SEED=20261208
TOP=3
TARGET="beta_spy"

def panel(b,h):
    p=al.labels(b,h)
    k=[]
    for s in SYMBOLS:
        x=kalman(b[s].adj_close);x["symbol"]=s;x["signal_date"]=x.index
        k.append(x.reset_index(drop=True))
    p=p.merge(pd.concat(k,ignore_index=True),on=["signal_date","symbol"],how="left",validate="one_to_one")
    state,receipt=regime_features(b["SPY"].adj_close)
    p["hmm_stress"]=p.signal_date.map(state)
    p=p.dropna(subset=MASKS["combined"]).sort_values(["signal_date","symbol"]).reset_index(drop=True)
    assert p.hmm_stress.between(0,1).all()
    return p,receipt

def quantiles(cal_y,cal_pred,test_pred):
    bias=float(np.mean(cal_y-cal_pred))
    residual=cal_y-cal_pred-bias
    return test_pred+bias,(test_pred+bias)[:,None]+np.quantile(residual,Q)[None,:]

def forecast(p,years,mask):
    cols=MASKS[mask];result={m:[] for m in METHODS};fold=[]
    for year in range(2017,2027):
        tr,ca,te=al.splits(p,TARGET,year,years)
        sc=StandardScaler().fit(tr[cols])
        a,b,c=[sc.transform(z[cols]) for z in (tr,ca,te)]
        raw={}
        for m in METHODS[:2]:
            est=al.estimator(m).fit(a,tr[TARGET].clip(-.5,.5))
            raw[m]=(est.predict(b),est.predict(c))
        raw["ensemble"]=tuple((raw["ridge"][j]+raw["hist_gradient"][j])*.5 for j in (0,1))
        actual=ca[TARGET].to_numpy();prior=float(actual.mean())
        for m in METHODS:
            pred,qs=quantiles(actual,*raw[m])
            z=te[["signal_date","symbol","exit_date","gross","hmm_stress",TARGET]].rename(columns={TARGET:"actual"}).copy()
            z["forecast"]=pred;z["baseline"]=prior
            for j,q in enumerate(Q):z[f"q{int(q*100):02d}"]=qs[:,j]
            ev=z[z.actual.notna()]
            fold.append({"model":m,"year":year,"train":len(tr),"calibration":len(ca),"inference":len(te),"evaluated":len(ev),
                         "train_last_exit":str(tr.exit_date.max().date()),"calibration_last_exit":str(ca.exit_date.max().date()),
                         "test_first_signal":str(te.signal_date.min().date()),**al.accuracy(ev)})
            result[m].append(z)
    return {m:pd.concat(z,ignore_index=True) for m,z in result.items()},fold

def distribution_stats(a):
    y=a.actual.to_numpy(float);qs=a[[f"q{int(q*100):02d}" for q in Q]].to_numpy(float)
    assert len(y)>0 and np.isfinite(qs).all() and (np.diff(qs,axis=1)>=0).all()
    e=y[:,None]-qs
    rows=[{"quantile":float(q),"n":len(y),"pinball":float(np.maximum(q*e[:,j],(q-1)*e[:,j]).mean()),
           "observed_cdf":float((e[:,j]<=0).mean())} for j,q in enumerate(Q)]
    return rows,{"coverage90":float(((y>=qs[:,0])&(y<=qs[:,4])).mean()),"width90":float((qs[:,4]-qs[:,0]).mean()),
                 "coverage50":float(((y>=qs[:,1])&(y<=qs[:,3])).mean()),"width50":float((qs[:,3]-qs[:,1]).mean())}

def anchor_dates(dates,h):
    z=dates[np.arange(len(dates))%(h+1)==0]
    return z[z<=dates[-h-1]]

def control_bank(p,anchors):
    """Common seeded uniform random ranks, matched selected slot count, no replacement."""
    rng=np.random.default_rng(SEED)
    bank=np.zeros((len(anchors),TOP+1,DRAWS));capacity=np.zeros(len(anchors),int)
    q=p[p.signal_date.isin(anchors)]
    groups={d:a.sort_values("symbol") for d,a in q.groupby("signal_date")}
    for i,d in enumerate(anchors):
        a=groups.get(d)
        if a is None:continue
        if a[TARGET].isna().any():raise ValueError("CONTROL_UNRESOLVED_OUTCOME")
        v=a[TARGET].to_numpy(float);capacity[i]=len(v)
        order=np.argsort(rng.random((DRAWS,len(v))),axis=1)[:,:TOP]
        vals=v[order].cumsum(axis=1)
        for k in range(1,min(TOP,len(v))+1):bank[i,k]=vals[:,k-1]
    return bank,capacity

def control(q,dates,h,cost,bank,capacity):
    a,anchors=al.select(q,dates,h,TOP,cost)
    count=a.groupby("signal_date").size().reindex(anchors,fill_value=0).to_numpy(int)
    assert (count<=capacity).all()
    chosen=a.groupby("signal_date").relative_net.sum().reindex(anchors,fill_value=0).to_numpy(float)
    obs=float(chosen.mean()/TOP)
    sims=(bank[np.arange(len(anchors)),count]-(cost/10000)*count[:,None]).mean(axis=0)/TOP
    return {"anchors":len(anchors),"selected":int(count.sum()),"observed_mean":obs,"random_mean":float(sims.mean()),
            "random_p05":float(np.quantile(sims,.05)),"random_p95":float(np.quantile(sims,.95)),
            "observed_minus_random_mean":float(obs-sims.mean()),"fraction_random_at_least_observed":float((sims>=obs).mean()),
            "draws":DRAWS}

def run_h(data,out,h,smoke=False):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    p,states=panel(b,h)
    dates=b["SPY"].index;dates=dates[dates>=pd.Timestamp("2017-01-01")]
    anchors=anchor_dates(dates,h)
    bank,capacity=control_bank(p,anchors)
    models=[];folds=[];quant=[];regimes=[];controls=[]
    for years in YEARS[:1] if smoke else YEARS:
        for mask in ("base","combined") if smoke else MASKS:
            forecasts,fs=forecast(p,years,mask)
            for method,q in forecasts.items():
                ident=f"h{h}_{years}y_{mask}_{method}"
                key={"id":ident,"horizon":h,"years":years,"mask":mask,"model":method}
                a=q[q.actual.notna()]
                d,interval=distribution_stats(a)
                models.append({**key,**al.accuracy(a),**al.rank_ic(a),**interval,"inference":len(q),"scientific_status":"HOLD"})
                folds.extend({**key,**f} for f in fs if f["model"]==method)
                quant.extend({**key,**r} for r in d)
                for regime,z in a.assign(regime=np.where(a.hmm_stress>=.5,"stress","quiet")).groupby("regime"):
                    _,di=distribution_stats(z);regimes.append({**key,"regime":regime,**al.accuracy(z),**di})
                for c in COSTS:controls.append({**key,"cost_bp":c,**control(q,dates,h,c,bank,capacity)})
                print("ADAPTIVE",ident,len(a),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,r in [("models",models),("folds",folds),("quantiles",quant),("regimes",regimes),("controls",controls)]:
        pd.DataFrame(r).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    dump(dest/"hmm_receipt.json",{"horizon":h,"annual_refits":states})
    return h

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    if smoke:hs=[run_h(data,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_h,data,out,h) for h in HORIZONS]):hs.append(f.result())
    counts={}
    for name in ("models","folds","quantiles","regimes","controls"):
        a=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        a.to_csv(out/(name+".csv"),index=False,float_format="%.12g");counts[name]=len(a)
    assert counts["models"]==(6 if smoke else 96)
    dump(out/"adaptive_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","counts":counts,"input_manifest_sha256":sha(data/"data_manifest.json"),"random_draws_per_control":DRAWS,"hmm_refits":[json.loads((out/f"h{h}"/"hmm_receipt.json").read_text()) for h in sorted(hs)],"raw_predictions_published":False,"control_is_descriptive_not_significance":True})
    print("ADAPTIVE_COMPLETE",counts,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args();run(a.data,a.out,a.workers,a.smoke)
