"""Batch03: pooled, purged, calibrated exploratory models; never live signals."""
import argparse, concurrent.futures, json, pathlib, sys, warnings
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, RidgeClassifier
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score, log_loss
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import load, features, dump, sha, HORIZONS, CORE, COLS, POLICY
SYMBOLS=[s for s in CORE if s!="IONQ"]
MODELS=("logistic","ridge","hist_gradient","random_forest")
FAMILIES=("core","regime","cross_asset","cross_section")
YEARS=(3,7)
THRESHOLDS=(.50,.55,.60)
COSTS=(20,40,80)
SEED=20261207
BASE_COLS=list(COLS)
REGIME_COLS=["spy_gap200","spy_vol20","vix_delta5","vix_high","spy_bear"]
ASSET_COLS=["smh_20","hyg_lqd_20","tlt_20","gld_20","qqq_spy_20","iwm_spy_20"]
CROSS_COLS=["rank_r20","rank_r60","rank_vol20","rank_gap20","breadth"]
FAMILY_COLS={"core":BASE_COLS,"regime":BASE_COLS+REGIME_COLS,
 "cross_asset":BASE_COLS+REGIME_COLS+ASSET_COLS,
 "cross_section":BASE_COLS+REGIME_COLS+ASSET_COLS+CROSS_COLS}
ALL_COLS=FAMILY_COLS["cross_section"]

def panel(b,h):
    spy=b["SPY"].adj_close;vix=b["^VIX"].adj_close
    ctx=pd.DataFrame(index=spy.index)
    ctx["spy_gap200"]=(spy/spy.rolling(200,min_periods=200).mean()-1).shift(1)
    ctx["spy_vol20"]=spy.pct_change(fill_method=None).rolling(20,min_periods=20).std().shift(1)
    ctx["vix_delta5"]=vix.pct_change(5,fill_method=None).shift(1)
    ctx["vix_high"]=(vix.shift(1)>=25).astype(float).where(vix.shift(1).notna())
    ctx["spy_bear"]=(ctx.spy_gap200<0).astype(float).where(ctx.spy_gap200.notna())
    def r(s):return b[s].adj_close.pct_change(20,fill_method=None)
    ctx["smh_20"]=r("SMH").shift(1);ctx["hyg_lqd_20"]=(r("HYG")-r("LQD")).shift(1)
    ctx["tlt_20"]=r("TLT").shift(1);ctx["gld_20"]=r("GLD").shift(1)
    ctx["qqq_spy_20"]=(r("QQQ")-r("SPY")).shift(1);ctx["iwm_spy_20"]=(r("IWM")-r("SPY")).shift(1)
    rows=[]
    for s in SYMBOLS:
        x=features(b[s],b["SPY"],b["^VIX"],h).join(ctx)
        x["symbol"]=s;x["signal_date"]=x.index;rows.append(x.reset_index(drop=True))
    p=pd.concat(rows,ignore_index=True)
    # Rank all contemporaneously available features BEFORE any future-label filter.
    for src in ("r20","r60","vol20","gap20"):
        p["rank_"+src]=p.groupby("signal_date")[src].rank(pct=True)
    x=p.r20.gt(0).where(p.r20.notna())
    p["breadth"]=x.groupby(p.signal_date).transform("mean")
    p["regime"]=np.where(p.vix_high==1,"high_vol",np.where(p.spy_bear==1,"bear","bull"))
    p=p.replace([np.inf,-np.inf],np.nan)
    # Common evaluation support across all four families; future label used for evaluation only.
    p=p.dropna(subset=ALL_COLS+["gross","entry_date","exit_date"]).sort_values(["signal_date","symbol"]).reset_index(drop=True)
    p["target"]=(p.gross>.002).astype(int)
    return p

def split(p,year,years):
    lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
    cal=pd.Timestamp(f"{year-1}-01-01");start=pd.Timestamp(f"{year-years}-01-01")
    train=p[(p.signal_date>=start)&(p.signal_date<cal)&(p.exit_date<cal)]
    calibration=p[(p.signal_date>=cal)&(p.signal_date<lo)&(p.exit_date<lo)]
    test=p[(p.signal_date>=lo)&(p.signal_date<hi)]
    if min(len(train),len(calibration),len(test))<100 or train.target.nunique()!=2 or calibration.target.nunique()!=2:
        raise ValueError("INSUFFICIENT_FOLD")
    assert train.exit_date.max()<calibration.signal_date.min()
    assert calibration.exit_date.max()<test.signal_date.min()
    return train,calibration,test

def model(name):
    if name=="logistic":return LogisticRegression(C=.2,max_iter=200,random_state=SEED)
    if name=="ridge":return RidgeClassifier(alpha=10)
    if name=="hist_gradient":return HistGradientBoostingClassifier(max_iter=48,max_leaf_nodes=15,learning_rate=.06,l2_regularization=1.,min_samples_leaf=100,early_stopping=False,random_state=SEED)
    if name=="random_forest":return RandomForestClassifier(n_estimators=32,max_depth=5,min_samples_leaf=100,max_samples=.60,n_jobs=1,random_state=SEED)
    raise ValueError(name)

def raw_score(est,x):
    if hasattr(est,"decision_function"):return np.asarray(est.decision_function(x),float)
    q=np.clip(est.predict_proba(x)[:,1],1e-6,1-1e-6)
    return np.log(q/(1-q))

def fit_predict(p,h,family,method,years):
    folds=[];preds=[]
    cols=FAMILY_COLS[family]
    for year in range(2017,2027):
        t,c,z=split(p,year,years)
        scaler=StandardScaler().fit(t[cols])
        a,b,d=[scaler.transform(x[cols]) for x in (t,c,z)]
        est=model(method).fit(a,t.target)
        cal_score=raw_score(est,b);test_score=raw_score(est,d)
        # Calibrate held-out prior year; no refit of primary model after calibration.
        cal=LogisticRegression(C=1.,max_iter=200,random_state=SEED).fit(cal_score.reshape(-1,1),c.target)
        q=cal.predict_proba(test_score.reshape(-1,1))[:,1]
        prior=float(c.target.mean());gross=c.gross.to_numpy(float)
        gain=float(gross[c.target.to_numpy()==1].mean())
        loss=float(gross[c.target.to_numpy()==0].mean())
        expected=q*gain+(1-q)*loss-.002
        target=z.target.to_numpy()
        pr=z[["signal_date","entry_date","exit_date","symbol","gross","target","regime"]].copy()
        pr["p"]=q;pr["prior"]=prior;pr["expected_net20"]=expected
        preds.append(pr)
        folds.append({"year":year,"train":len(t),"calibration":len(c),"test":len(z),"train_last_exit":str(t.exit_date.max().date()),"calibration_last_exit":str(c.exit_date.max().date()),"test_first_signal":str(z.signal_date.min().date()),"brier":float(np.mean((q-target)**2)),"baseline_brier":float(np.mean((prior-target)**2)),"mean_probability":float(q.mean()),"observed_win":float(target.mean())})
    return pd.concat(preds,ignore_index=True),folds

def diag(pr):
    y=pr.target.to_numpy();q=pr.p.to_numpy();prior=pr.prior.to_numpy()
    bins=np.minimum((q*10).astype(int),9)
    ece=0.;rel=[]
    for k in range(10):
        mask=bins==k
        n=int(mask.sum())
        if n:
            mean=float(q[mask].mean());win=float(y[mask].mean())
            ece+=n/len(q)*abs(mean-win)
        else:mean=win=None
        rel.append({"bin":k,"n":n,"predicted":mean,"observed":win})
    brier=float(np.mean((q-y)**2));base=float(np.mean((prior-y)**2))
    return {"n":len(y),"auc":float(roc_auc_score(y,q)) if np.unique(y).size==2 else None,"brier":brier,"baseline_brier":base,"brier_skill":1-brier/base if base else None,"log_loss":float(log_loss(y,np.clip(q,1e-8,1-1e-8),labels=[0,1])),"ece":ece,"expected_net20_mean":float(pr.expected_net20.mean()),"realized_net20_mean":float((pr.gross-.002).mean()),"mean_probability":float(q.mean()),"observed_win":float(y.mean())},rel

def select_nonoverlap(pr,threshold):
    keep=[]
    for _,g in pr.groupby("symbol",sort=False):
        last=pd.Timestamp("1900-01-01")
        for r in g.loc[g.p>=threshold,["signal_date","exit_date"]].itertuples():
            if r.signal_date>last:keep.append(r.Index);last=r.exit_date
    return pr.loc[keep]

def selection(pr,threshold,cost):
    a=select_nonoverlap(pr,threshold)
    r=a.gross.to_numpy(float)-cost/10000
    if len(r)==0:return {"n":0,"mean":None,"win":None,"expected_net":None,"tail_p05":None,"expected_shortfall05":None,"profit_factor":None}
    q=float(np.quantile(r,.05));loss=-r[r<0].sum()
    return {"n":len(r),"mean":float(r.mean()),"win":float((r>0).mean()),"expected_net":float((a.expected_net20-(cost-20)/10000).mean()),"tail_p05":q,"expected_shortfall05":float(r[r<=q].mean()),"profit_factor":float(r[r>0].sum()/loss) if loss>0 else None}

def run_h(data,out,h,smoke=False):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    p=panel(b,h)
    combos=[(f,model,y) for f in FAMILIES for model in MODELS for y in YEARS]
    if smoke:combos=[("cross_section","ridge",3),("regime","hist_gradient",7)]
    result=[];folds=[];sels=[];reliability=[];regimes=[]
    for family,method,years in combos:
        pr,fs=fit_predict(p,h,family,method,years)
        ident=f"h{h}_{family}_{method}_{years}y"
        key={"id":ident,"horizon":h,"family":family,"model":method,"train_years":years}
        stats,rel=diag(pr);result.append({**key,**stats})
        folds.extend({**key,**x} for x in fs);reliability.extend({**key,**x} for x in rel)
        for regime,x in pr.groupby("regime"):
            d,_=diag(x);regimes.append({**key,"regime":regime,**d})
        for th in THRESHOLDS:
            for cost in COSTS:sels.append({**key,"threshold":th,"cost_bp":cost,**selection(pr,th,cost)})
        print("STRATEGY",ident,len(pr),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,rows in [("models",result),("folds",folds),("selection",sels),("reliability",reliability),("regimes",regimes)]:pd.DataFrame(rows).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    return h

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    if smoke:hs=[run_h(data,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_h,data,out,h) for h in HORIZONS]):hs.append(f.result())
    for name in ("models","folds","selection","reliability","regimes"):
        frame=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        frame.to_csv(out/(name+".csv"),index=False,float_format="%.12g")
    n=len(pd.read_csv(out/"models.csv"))
    assert n==(2 if smoke else 128)
    dump(out/"strategy_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","models":n,"folds":n*10,"selection_cells":n*9,"reliability_bins":n*10,"excluded_identity":["IONQ"],"data_manifest_sha256":sha(data/"data_manifest.json"),"raw_predictions_published":False})
    print("STRATEGY_COMPLETE",n,n*9,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args()
    run(a.data,a.out,a.workers,a.smoke)
