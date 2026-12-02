"""Frozen Bull expected-net-return and fixed Bear combination research, not live."""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge,LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

SOURCE="06c66c0fea6de93eeb581ce856d648d24c0ff942"
DATA_DIGEST="4808dedf3b18883b0c1e3103b6760f5fcc51a1d5bd9def05b754558a06102436"
RESULT_DIGEST="2db1d9628ae6e4b9b7cdf76e60092efab4bb97a3ebdab1bdc1967151ce059d6d"
CORE="SPY QQQ QLD IWM AAPL MSFT AMZN GOOGL META NVDA AMD AVGO MU TSLA PLTR IONQ COIN MSTR JPM XOM".split()
EXCLUDE={"QLD","IONQ","COIN","MSTR"}
KEY=["symbol","signal_date","entry_date","exit_date"]
MODES=("LOGISTIC","TREND","RANK_RIDGE","RANK_PRIOR","RANK_EV","FILTER_RIDGE","FILTER_EV","ALL_RIDGE","ALL_EV","ALL_PRIOR")
COMBOS=("LOGISTIC","ALL_RIDGE","ALL_EV")

def verify(root,n,expected):
    files={}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():raise ValueError("symlink")
        if p.is_file():files[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    if len(files)!=n or hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=expected:
        raise ValueError("frozen member mismatch")

def keyframe(x):
    x=x.copy()
    for k in KEY[1:]:x[k]=pd.to_datetime(x[k]).dt.strftime("%Y-%m-%d")
    return x

def fillkeys(x):
    return set(map(tuple,keyframe(x)[KEY].itertuples(index=False,name=None))) if len(x) else set()

def bull_gate(f):
    return f.spy_above200_lag.ge(.5)&f.vix_lag.le(35.)

def split_panel(f,year):
    dt=pd.Timestamp(f"{year}-01-01")
    tr=f.loc[f.signal_date.lt(dt)&f.exit_date.lt(dt)&bull_gate(f)&f.net_return.notna()].copy()
    te=f.loc[f.signal_date.dt.year.eq(year)&bull_gate(f)&f.net_return.notna()].copy()
    if len(tr)<252 or len(te)<10 or tr.net_return.gt(0).nunique()!=2:
        raise ValueError("insufficient annual data")
    if not tr.exit_date.lt(dt).all() or not te.signal_date.ge(dt).all():raise ValueError("time split")
    return tr,te

def ridge():
    return make_pipeline(SimpleImputer(strategy="median",keep_empty_features=True),StandardScaler(),Ridge(alpha=10.,solver="lsqr"))

def fit_predict(tr,te,cols):
    """Only historical mature labels fit; no future test labels are consumed."""
    y=tr.net_return
    x=tr[cols];tx=te[cols]
    wins=y.gt(0)
    direct=ridge().fit(x,y).predict(tx)
    classifier=make_pipeline(SimpleImputer(strategy="median",keep_empty_features=True),StandardScaler(),
                 LogisticRegression(C=.2,random_state=42,max_iter=500))
    p=classifier.fit(x,wins.astype(int)).predict_proba(tx)[:,1]
    gain=np.maximum(0.,ridge().fit(x.loc[wins],y.loc[wins]).predict(tx))
    loss=np.maximum(0.,-ridge().fit(x.loc[~wins],y.loc[~wins]).predict(tx))
    prior=te.symbol.map(tr.groupby("symbol").net_return.mean()).fillna(y.mean()).to_numpy()
    out=pd.DataFrame({"ridge":direct,"ev":p*gain-(1-p)*loss,"prior":prior,"p_win":p},index=te.index)
    if not np.isfinite(out).all().all():raise ValueError("nonfinite prediction")
    return out

def select_gap1(f,sessions):
    ix={d:i for i,d in enumerate(sessions)};keep=[]
    for _,g in f.groupby("symbol",sort=True):
        last=-10**9
        for r in g.sort_values("signal_date").itertuples():
            i,j=ix[r.signal_date],ix[r.exit_date]
            if j!=i+4:raise ValueError("horizon")
            if i>last:
                keep.append(r.Index);last=j
    return f.loc[keep].copy()

def metric(f,field):
    p=f[field].to_numpy(float);y=f.net_return.to_numpy(float)
    if not np.isfinite(p).all():raise ValueError("bad prediction")
    pos=p>0
    cor=np.corrcoef(p,y)[0,1] if np.std(p)>0 and np.std(y)>0 else None
    ds=[]
    for _,g in f.groupby("signal_date"):
        if len(g)<=3:continue
        z=g.sort_values([field,"symbol"],ascending=[False,True])
        ds.append(float(z.iloc[:3].net_return.mean()-z.iloc[3:].net_return.mean()))
    return dict(n=len(y),pred_mean=float(p.mean()),actual_mean=float(y.mean()),
                rmse=float(np.sqrt(np.mean((p-y)**2))),correlation=float(cor) if cor is not None else None,
                positive_n=int(pos.sum()),positive_mean=float(y[pos].mean()) if pos.any() else None,
                nonpositive_mean=float(y[~pos].mean()) if (~pos).any() else None,
                positive_win=float((y[pos]>0).mean()) if pos.any() else None,
                equal_date_top3_minus_rest=float(np.mean(ds)) if ds else None,rank_dates=len(ds))

def paired_boot(a,b):
    x=np.log1p(a.daily_return.to_numpy());y=np.log1p(b.daily_return.to_numpy());n=len(x)
    rng=np.random.default_rng(42);z=[]
    for _ in range(10):
        i=((rng.integers(n,size=(1000,int(np.ceil(n/20)),1))+np.arange(20))%n).reshape(1000,-1)[:,:n]
        z.extend(np.expm1(x[i].sum(axis=1))-np.expm1(y[i].sum(axis=1)))
    z=np.asarray(z)
    return dict(delta=float(np.expm1(x.sum())-np.expm1(y.sum())),n=len(z),
                p025_p50_p975=np.quantile(z,[.025,.5,.975]).tolist(),nonpositive=float((z<=0).mean()))

def replay_check(rebuilt,archived,score=True):
    j=keyframe(rebuilt).merge(keyframe(archived),on=KEY,how="outer",validate="one_to_one",indicator=True)
    if not j._merge.eq("both").all():raise ValueError("original key mismatch")
    d=float((j.net_return_x-j.net_return_y).abs().max())
    p=float((j.probability_x-j.probability_y).abs().max()) if score else None
    if d>1e-10 or (score and p>2e-6):raise ValueError("original label/score mismatch")
    return dict(n=len(j),label_error=d,score_error=p)

def run(root):
    data=root/"data";results=root/"results";src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    sys.path.insert(0,str(src/"research/kalman_daily20"))
    import train,portfolio,regime_challenger as bear
    market=data/"market";features=data/"features";ctx=train.context_frame(market)
    prices={s:train.load_bars(train.market_file(market,s))[["open","close"]] for s in CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    nr=0
    for s,px in prices.items():
        if s=="^VIX":continue
        f=pd.read_csv(results/"research/factor_lineage"/(s.lower()+".csv.gz"))
        if not np.array_equal(px.index.strftime("%Y-%m-%d"),f.session) or not np.allclose(px.close,f.daily20_adjusted_close,rtol=0,atol=1e-7):raise ValueError("lineage")
        nr+=len(px)
    sessions=portfolio.validate_sessions(prices);state=portfolio.market_state(prices)
    if (len(prices),nr,len(sessions),str(sessions[-1].date()))!=(26,59150,727,"2026-11-23"):raise ValueError("coverage")
    frames=[];oos=[];trend=[];folds=0;completed=0
    for s in CORE:
        f=train.feature_frame(s,market,features,ctx,20.)
        x=f.copy();x["symbol"]=s;x["signal_date"]=x.index;frames.append(x)
        logpieces=[];rulepieces=[]
        for y in (2024,2025,2026):
            fit,test,_=train.model_year(f,y)
            if fit is None:raise ValueError("original fold abstention")
            folds+=1;completed+=len(test)
            ok=bull_gate(test)
            q=test.loc[ok].copy();q["symbol"]=s;q["signal_date"]=q.index;q["probability"]=q.prob
            q["strategy"]="LOGISTIC";q["regime"]="BULL";oos.append(q)
            logpieces.append(test.loc[ok&test.prob.ge(.6)])
            r=ok&test.sma50_gap.gt(0)&test.macd_hist.gt(0)&test.rsi14.between(45,70)
            rulepieces.append(test.loc[r])
        trend.extend(dict(symbol=s,**r) for r in train.nonoverlap(pd.concat(rulepieces),"TREND_RULE"))
    panel=pd.concat(frames,ignore_index=True);e=pd.concat(oos,ignore_index=True)
    raw=e.loc[e.probability.ge(.6)].copy()
    if (folds,completed,len(raw))!=(60,14460,1200) or e.duplicated(["symbol","signal_date"]).any():raise ValueError("original coverage")
    old=pd.read_csv(results/"research/oos_trades.csv")
    old_log=old.loc[old.strategy.eq("LOGISTIC")].copy()
    old_trend=old.loc[old.strategy.eq("TREND_RULE")].copy()
    rebuilt=select_gap1(raw,sessions)
    parity={"LOGISTIC":replay_check(rebuilt,old_log),"TREND":replay_check(pd.DataFrame(trend),old_trend,False)}
    if parity["LOGISTIC"]["n"]!=439 or parity["TREND"]["n"]!=1061:raise ValueError("archive count")
    old_bear=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv")
    old_bear=old_bear.loc[old_bear.candidate_family.eq("BEAR_LOGISTIC")]
    if len(old_bear)!=89:raise ValueError("bear archive")
    print("ORIGINAL_MODEL_PARITY",folds,completed,len(raw),json.dumps(parity),flush=True)
    output=[];profiles={};stress={};training=[];audit=0;maxerr=0.
    for cohort,ex in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        p=panel.loc[~panel.symbol.isin(ex)].copy()
        ep=e.loc[~e.symbol.isin(ex)].copy().reset_index(drop=True)
        for k in ("ridge","ev","prior","p_win"):ep[k]=np.nan
        for y in (2024,2025,2026):
            tr,te=split_panel(p,y)
            pred=fit_predict(tr,te,train.COLUMNS)
            x=pd.concat([te[["symbol","signal_date"]],pred],axis=1)
            m=ep.loc[ep.signal_date.dt.year.eq(y),["symbol","signal_date"]].merge(x,on=["symbol","signal_date"],how="left",validate="one_to_one")
            if len(m)!=len(te) or m[["ridge","ev","prior","p_win"]].isna().any().any():raise ValueError("prediction join")
            ep.loc[ep.signal_date.dt.year.eq(y),["ridge","ev","prior","p_win"]]=m[["ridge","ev","prior","p_win"]].to_numpy()
            training.append(dict(cohort=cohort,year=y,train_rows=len(tr),test_rows=len(te),max_train_exit=str(tr.exit_date.max().date()),
                                 train_mean=float(tr.net_return.mean())))
        if not np.isfinite(ep[["ridge","ev","prior","p_win"]]).all().all():raise ValueError("missing predictions")
        orig=select_gap1(ep.loc[ep.probability.ge(.6)],sessions)
        old_subset=old_log.loc[~old_log.symbol.isin(ex)]
        replay_check(orig,old_subset)
        # Filter only after preserving the original candidate nonoverlap state.
        subsets={"LOGISTIC":orig,"RANK_RIDGE":orig,"RANK_PRIOR":orig,"RANK_EV":orig,
                 "FILTER_RIDGE":orig.loc[orig.ridge.gt(0)],"FILTER_EV":orig.loc[orig.ev.gt(0)],
                 "ALL_RIDGE":select_gap1(ep.loc[ep.ridge.gt(0)],sessions),
                 "ALL_EV":select_gap1(ep.loc[ep.ev.gt(0)],sessions),
                 "ALL_PRIOR":select_gap1(ep.loc[ep.prior.gt(0)],sessions)}
        ranks={"LOGISTIC":"probability","RANK_RIDGE":"ridge","RANK_PRIOR":"prior","RANK_EV":"ev",
               "FILTER_RIDGE":"ridge","FILTER_EV":"ev","ALL_RIDGE":"ridge","ALL_EV":"ev","ALL_PRIOR":"prior"}
        events={}
        for name,v in subsets.items():
            ev=portfolio.prepared_events(v,prices,state,strategy="LOGISTIC",excluded=set())
            rmap={(r.symbol,r.signal_date):r for r in v.itertuples()}
            events[name]=[{**r,"priority":float(getattr(rmap[(r["symbol"],r["signal_date"])],ranks[name]))} for r in ev]
        events["TREND"]=portfolio.prepared_events(old_trend,prices,state,strategy="TREND_RULE",excluded=ex)
        bear_events=portfolio.prepared_events(old_bear,prices,state,strategy="LOGISTIC",excluded=ex)
        profiles[cohort]={"eligible":len(ep),"raw_logistic":int(ep.probability.ge(.6).sum()),
                          "candidate_counts":{k:len(v) for k,v in events.items()},
                          "all_eligible_metrics":{k:metric(ep,k) for k in ("ridge","ev","prior")},
                          "original_candidate_metrics":{k:metric(orig,k) for k in ("ridge","ev","prior")},
                          "annual":{str(y):{k:metric(ep.loc[ep.signal_date.dt.year.eq(y)],k) for k in ("ridge","ev","prior")} for y in (2024,2025,2026)}}
        for cap in (3,5):
            for cost in (20,40,80):
                curves={}
                def add(ev,name,asset):
                    px=prices if asset=="STOCKS" else {**prices,**{r["symbol"]:prices[asset] for r in ev}}
                    c,h,sk=portfolio.simulate(ev,px,sessions,strategy=name,cohort=cohort,max_positions=cap,allocation=1/cap,round_trip_cost_bps=cost)
                    if c.cash.lt(-1e-6).any() or c.active_positions.gt(cap).any() or c.active_positions.iloc[-1]:raise ValueError("cash cap")
                    if abs(float(h.net_pnl.sum() if len(h) else 0)-(c.equity.iloc[-1]-100000))>1e-5:raise ValueError("pnl")
                    m=portfolio.performance(c)
                    output.append(dict(cohort=cohort,cap=cap,cost_bp=cost,asset=asset,mode=name,candidates=len(ev),fills=len(h),skips=sk,**m))
                    return c,h,m
                for name in MODES:
                    for asset in ("STOCKS","SMH"):
                        c,h,m=add(events[name],name,asset)
                        if asset=="STOCKS":
                            stockkeys=fillkeys(h);curves[name]=c
                            if name in ("LOGISTIC","TREND"):
                                v=old_log if name=="LOGISTIC" else old_trend
                                strat="LOGISTIC" if name=="LOGISTIC" else "TREND_RULE"
                                vv=portfolio.prepared_events(v,prices,state,strategy=strat,excluded=ex)
                                cc,hh,_=portfolio.simulate(vv,prices,sessions,strategy=name,cohort=cohort,max_positions=cap,allocation=1/cap,round_trip_cost_bps=cost)
                                err=float((c.equity-cc.equity).abs().max())
                                if err>1e-6 or fillkeys(h)!=fillkeys(hh):raise ValueError("archive ledger parity")
                                maxerr=max(maxerr,err);audit+=1
                        else:output[-1]["matched_stock_fill_keys"]=stockkeys==fillkeys(h)
                for k in COMBOS:
                    # Preserve original Bear candidate dates, priority, costs, and gap.
                    c,h,m=add(events[k]+bear_events,k+"_PLUS_BEAR","STOCKS");curves[k+"_PLUS_BEAR"]=c
                if (cohort,cap,cost)==("EXCLUDE_HIGH_RISK",5,20):
                    compare=[(k,"LOGISTIC") for k in MODES if k!="LOGISTIC"]+[(k+"_PLUS_BEAR","LOGISTIC_PLUS_BEAR") for k in COMBOS[1:]]
                    stress={a+" minus "+b:paired_boot(curves[a],curves[b]) for a,b in compare}
        print("COHORT_DONE",cohort,json.dumps({"eligible":len(ep),"candidate_counts":profiles[cohort]["candidate_counts"]}),flush=True)
    if (len(output),audit,len(training),len(stress))!=(276,24,6,11):raise ValueError("scenario coverage")
    return dict(schema="kalman-bull-expected-return-v1",research_only=True,approved_live=False,production_writes=False,new_holdout=False,
                source_finality_certified=False,source_sha=SOURCE,member_digests=[DATA_DIGEST,RESULT_DIGEST],
                original_folds=folds,original_parity=parity,original_ledger_audit=audit,original_max_error=maxerr,
                sessions=727,training=training,profiles=profiles,scenarios=output,stress=stress,
                limitations=["Previously inspected fixed universe, no independent holdout or point-in-time certification.",
                             "Models pooled separately per cohort using mature prior-year bull observations only. Fixed alpha10 and C=.2.",
                             "All eligibility and expected-positive filters frozen at 20bp label convention; 40/80bp cost sensitivity does not retrain or retune.",
                             "Ridge and conditional gain/loss regressions use 21 original features. Unbalanced pooled classifier is not claimed calibrated.",
                             "Expected-value filtering uses gross minus nominal20bp labels; cash uses symmetric entry/exit friction.",
                             "Original Bear signals fixed; combined portfolios can compete for cash. All SMH lots retain source-symbol identity.",
                             "Descriptive paired block bootstrap; no model promotion or optimization against results."])
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();r=run(Path(a.root))
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("BULL_EXPECTED_RETURN_OK",len(r["scenarios"]),r["original_ledger_audit"],r["original_max_error"],flush=True)
