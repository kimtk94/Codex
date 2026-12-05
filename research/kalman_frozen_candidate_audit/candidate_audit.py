"""Historical research candidate parity, not a collector or order generator."""
from __future__ import annotations
import hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd
import exchange_calendars as xc

import prefix_audit as pa
from bull_expected import CORE,EXCLUDE,SOURCE,DATA_DIGEST,RESULT_DIGEST,verify,bull_gate,fit_predict,split_panel,select_gap1
KEY=["symbol","signal_date","entry_date","exit_date"]
MODES=("BULL_LOGISTIC","BEAR_LOGISTIC","HALF_BULL_EV","FIXED60_EV")

def keys(df):
    d=df.copy()
    for k in KEY[1:]:d[k]=pd.to_datetime(d[k]).dt.normalize()
    if d.duplicated(KEY).any():raise ValueError("duplicate keys")
    return set(d[KEY].itertuples(index=False,name=None))

def schedule(cal):
    """Calendar-derived planned dates only, no price or settlement inputs."""
    if cal.has_duplicates or not cal.is_monotonic_increasing:raise ValueError("calendar order")
    e=xc.get_calendar("XNYS",start="2023-12-01",end="2027-01-10")
    ext=e.sessions_in_range(cal[0],cal[-1]+pd.Timedelta(days=20))
    if not ext[:len(cal)].equals(cal):raise ValueError("calendar coverage")
    return pd.DataFrame({"signal_date":cal,"entry_date":ext[1:len(cal)+1],
                         "exit_date":ext[4:len(cal)+4]}).set_index("signal_date",drop=False)

def choose(candidates,dates):
    """Fixed historical candidate cooldown by scheduled sessions, no outcomes."""
    required={"symbol","signal_date","score","scale"}
    if set(candidates.columns)!=required:raise ValueError("candidate schema")
    if candidates.duplicated(["symbol","signal_date"]).any():raise ValueError("duplicate")
    if not np.isfinite(candidates[["score","scale"]]).all().all():raise ValueError("numeric")
    if not candidates.scale.gt(0).all() or not candidates.scale.le(1).all():raise ValueError("scale")
    a=candidates.merge(dates.reset_index(drop=True),on="signal_date",validate="many_to_one",how="left")
    if a[["entry_date","exit_date"]].isna().any().any():raise ValueError("calendar missing")
    keep=[]
    for _,g in a.groupby("symbol",sort=True):
        last=pd.Timestamp("1900-01-01")
        for r in g.sort_values("signal_date").itertuples():
            if r.signal_date>last:
                keep.append(r.Index);last=r.exit_date
    return a.loc[keep].copy()

def rows(s,x,p,scale=1.):
    return pd.DataFrame(dict(symbol=s,signal_date=x.index,score=np.asarray(p,dtype=float),
                             scale=np.broadcast_to(scale,len(x)))).reset_index(drop=True)

def assert_score(a,b):
    err=float(np.max(np.abs(np.asarray(a)-np.asarray(b)))) if len(a) else 0.
    if err>2e-6:raise ValueError("score parity")
    return err

def lag_diagnostic(vix, exchange_sessions, session, prior_session):
    # Do not change the existing lag or invent a replacement price.
    i=vix.index.get_loc(session)
    if not isinstance(i,(int,np.integer)) or i<=0:
        raise ValueError("VIX row order")
    previous=vix.index[i-1]
    return dict(vix_previous_row=str(previous.date()),
        prior_row_is_exchange_session=bool(previous in exchange_sessions),
        prior_row_close_missing=bool(pd.isna(vix.iloc[i-1])),
        actual_prior_exchange_close_available=bool(pd.notna(vix.get(prior_session))),
        current_close_available=bool(pd.notna(vix.get(session))))

def run(out_dir):
    from train import COLUMNS,model,model_split,model_year,feature_frame
    import regime_challenger as bear
    import portfolio
    from daily20 import market_file,load_bars
    ROOT=pa.ROOT
    data=ROOT/"data";results=ROOT/"results";src=ROOT/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    market=data/"market";features=data/"features"
    symbols=list(dict.fromkeys(CORE+list(pa.CONTEXT)))
    bars={s:load_bars(market_file(market,s)) for s in symbols}
    cal=portfolio.validate_sessions({s:p[["open","close"]] for s,p in bars.items()})
    if len(cal)!=727 or str(cal[-1].date())!="2026-11-23":raise ValueError("scope")
    dates=schedule(cal);ctx=pa.context(bars)
    ctx_old=pa.train.context_frame(market)
    historic=[];features_only=[];folds=[];pieces={k:[] for k in MODES};maxerr=0.;coverage=[]
    for s in CORE:
        raw=pd.read_parquet(market_file(market,s))
        q=pa.predictors(bars[s],pa.normalized(pa.build_talib_features(raw)),ctx)
        old=feature_frame(s,market,features,ctx_old,20.)
        if not q.index.equals(old.index) or not np.allclose(q[COLUMNS].to_numpy(),old[COLUMNS].to_numpy(),
                atol=pa.ATOL,rtol=pa.RTOL,equal_nan=True):raise ValueError("feature parity")
        if len(q.loc[:cal[0]])<252:raise ValueError("warmup")
        a=old.copy();a["symbol"]=s;a["signal_date"]=a.index;historic.append(a)
        z=q.reindex(cal).copy();z["symbol"]=s;z["signal_date"]=z.index;features_only.append(z)
        for y in (2024,2025,2026):
            # Mature, purged historical training labels stay separate from all test inputs.
            tr,oldtest=model_split(old,y)
            x=q.loc[cal[cal.year==y],COLUMNS].copy()
            if len(x)<10 or len(tr)<252 or tr.net_return.gt(0).nunique()!=2:raise ValueError("fold")
            if not tr.exit_date.lt(pd.Timestamp(f"{y}-01-01")).all():raise ValueError("purge")
            for mode in ("BULL_LOGISTIC","BEAR_LOGISTIC"):
                train=tr if mode=="BULL_LOGISTIC" else tr.loc[bear.bear_gate(tr)]
                if len(train)<(252 if mode=="BULL_LOGISTIC" else 126) or train.net_return.gt(0).nunique()!=2:raise ValueError("training")
                f=model().fit(train[COLUMNS],train.net_return.gt(0).astype(int))
                prob=pd.Series(f.predict_proba(x)[:,1],index=x.index)
                # Compare to the old outcome-filtered test only after predictions exist.
                _,oldq,_=(model_year(old,y) if mode=="BULL_LOGISTIC" else bear.fit_bear_year(old,y))
                err=assert_score(prob.reindex(oldq.index),oldq.prob)
                maxerr=max(maxerr,err)
                gate=bull_gate(x) if mode=="BULL_LOGISTIC" else bear.bear_gate(x)
                allowed=gate&prob.ge(.6)
                pieces[mode].append(rows(s,x.loc[allowed],prob.loc[allowed]))
                folds.append(dict(symbol=s,year=y,mode=mode,train=len(train),test=len(x),completed_test=len(oldq),
                                  gate=int(gate.sum()),qualified=int(allowed.sum()),max_score_error=err))
    panel=pd.concat(historic,ignore_index=True)
    panel=panel.loc[~panel.symbol.isin(EXCLUDE)].copy()
    all_features=pd.concat(features_only,ignore_index=True)
    predframe=all_features.loc[~all_features.symbol.isin(EXCLUDE)].copy()
    # Preserve the original model and imputation. Describe missingness only.
    mask=predframe[COLUMNS].isna()
    bad=predframe.loc[mask.any(axis=1)].copy()
    bull=bull_gate(predframe);bg=bear.bear_gate(predframe)
    count_by_date=bad.groupby("signal_date").size()
    missing=dict(primary16_rows=len(predframe),missing_rows=len(bad),missing_cells=int(mask.sum().sum()),
        all20_missing_rows=int(all_features[COLUMNS].isna().any(axis=1).sum()),
        by_feature={k:int(v) for k,v in mask.sum().items()},
        by_year={str(int(k)):int(v) for k,v in bad.groupby(bad.signal_date.dt.year).size().items()},
        dates_with_missingness=len(count_by_date),all_16_symbols_missing_dates=int(count_by_date.eq(16).sum()),
        missing_bull_gate=int((mask.any(axis=1)&bull).sum()),missing_bear_gate=int((mask.any(axis=1)&bg).sum()),
        missing_neither_gate=int((mask.any(axis=1)&~(bull|bg)).sum()),dates=[])
    for dt,n in count_by_date.items():
        i=cal.get_loc(dt)
        prev=cal[i-1] if i else bars["SPY"].index[bars["SPY"].index.get_loc(dt)-1]
        missing["dates"].append(dict(date=str(dt.date()),rows=int(n),prior_session=str(prev.date()),
            missing_current_context=[k for k in pa.CONTEXT if dt not in bars[k].index],
            missing_prior_context=[k for k in pa.CONTEXT if prev not in bars[k].index],
            **lag_diagnostic(bars["^VIX"]["close"],bars["SPY"].index,dt,prev)))
    missing["vix_holiday_placeholder_dates"]=sum(
        not r["prior_row_is_exchange_session"] and r["prior_row_close_missing"]
        and r["actual_prior_exchange_close_available"] and r["current_close_available"]
        for r in missing["dates"])
    missing_keys=set(bad[["symbol","signal_date"]].itertuples(index=False,name=None))
    missing["policy_counts"]=[]

    ev_reference={k:[] for k in ("HALF_BULL_EV","FIXED60_EV")}
    evchecks=[]
    for y in (2024,2025,2026):
        tr,oldtest=split_panel(panel,y)
        x=predframe.loc[predframe.signal_date.dt.year.eq(y)&bull_gate(predframe)].copy()
        x=x[["symbol","signal_date",*COLUMNS]].reset_index(drop=True)
        p=fit_predict(tr,x[["symbol",*COLUMNS]],COLUMNS)
        oldpred=fit_predict(tr,oldtest[["symbol",*COLUMNS]],COLUMNS)
        ref=oldtest[["symbol","signal_date"]].copy();ref["old"]=oldpred.ev
        new=x[["symbol","signal_date"]].copy();new["new"]=p.ev
        j=ref.merge(new,on=["symbol","signal_date"],validate="one_to_one")
        if len(j)!=len(ref):raise ValueError("EV key coverage")
        err=assert_score(j.old,j.new);maxerr=max(maxerr,err)
        med=float(tr.loc[tr.natr14.gt(0),"natr14"].median())
        if med<=0:raise ValueError("training volatility")
        for mode,threshold in (("HALF_BULL_EV",0.),("FIXED60_EV",.006)):
            ok=p.ev.gt(threshold);z=x.loc[ok]
            size=np.full(len(z),.5) if mode=="HALF_BULL_EV" else np.minimum(1.,med/z.natr14.to_numpy())
            pieces[mode].append(pd.DataFrame(dict(symbol=z.symbol,signal_date=z.signal_date,score=p.ev.loc[ok],scale=size)).reset_index(drop=True))
            prev=oldtest.loc[oldpred.ev.gt(threshold)].copy()
            prev["score"]=oldpred.ev.loc[prev.index]
            ev_reference[mode].append(prev)
        evchecks.append(dict(year=y,test=len(x),completed_test=len(oldtest),max_score_error=err))
    original=pd.read_csv(results/"research/oos_trades.csv");original=original.loc[original.strategy.eq("LOGISTIC")]
    br=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");br=br.loc[br.candidate_family.eq("BEAR_LOGISTIC")]
    references={"BULL_LOGISTIC":original,"BEAR_LOGISTIC":br}
    for mode,parts in ev_reference.items():
        references[mode]=select_gap1(pd.concat(parts),cal)
    summaries=[];calendar_checks=0;tail_total=0
    for mode,parts in pieces.items():
        raw=pd.concat(parts,ignore_index=True)
        a=choose(raw,dates)
        # Completed-scope comparison only: the selector itself never receives outcome labels.
        mature=a.loc[a.exit_date.le(cal[-1])]
        r=references[mode]
        if keys(mature)!=keys(r):raise ValueError("historical candidate mismatch "+mode)
        rr=r.copy()
        for k in KEY[1:]:rr[k]=pd.to_datetime(rr[k])
        j=mature.merge(rr,on=KEY,validate="one_to_one")
        err=assert_score(j.score_x if "score_x" in j else j.score,
                         j.score_y if "score_y" in j else j.probability)
        maxerr=max(maxerr,err)
        for k in ("entry_date","exit_date"):
            expected=dates.loc[j.signal_date,k].to_numpy()
            if not np.array_equal(expected,j[k].to_numpy()):raise ValueError("horizon")
            calendar_checks+=len(j)
        tail=a.loc[a.exit_date.gt(cal[-1])]
        tail_total+=len(tail)
        def count_missing(df):
            return sum(k in missing_keys for k in df[["symbol","signal_date"]].itertuples(index=False,name=None))
        missing["policy_counts"].append(dict(mode=mode,scope="PRIMARY16",
            raw_missing=count_missing(raw),selected_missing=count_missing(a),
            matured_selected_missing=count_missing(mature)))
        summaries.append(dict(mode=mode,scope="PRIMARY16" if mode.endswith("EV") else "ALL20",
            raw_candidates=len(raw),historical_raw_candidates=int(raw.signal_date.le(cal[-5]).sum()),
            selected=len(a),mature_selected=len(mature),reference_keys=len(r),unsettled_selected=len(tail),
            max_score_error=err,primary16_mature=int((~mature.symbol.isin(EXCLUDE)).sum()),
            primary16_unsettled=int((~tail.symbol.isin(EXCLUDE)).sum())))
    if len(folds)!=120 or len(evchecks)!=3:raise ValueError("fold scope")
    out=dict(schema="kalman-historical-outcome-free-candidate-audit-v1",research_only=True,capture_authorized=False,
        new_holdout=False,source_finality_certified=False,production_writes=False,live_changes=False,
        original_source=SOURCE,frozen_members=187,sessions=len(cal),symbol_date_rows=len(cal)*len(CORE),
        scheduled_dates_verified=calendar_checks,fold_checks=len(folds),ev_folds=evchecks,
        max_score_error=maxerr,unsettled_selected_count=tail_total,candidate_comparisons=summaries,
        missing_feature_rows=int(predframe[COLUMNS].isna().any(axis=1).sum()),missingness=missing,
        limitations=["Previously inspected adjusted snapshot only; no PIT source authenticity or new signal capture.",
         "Historical fixed candidate lists compared only after selection; no entry/exit prices used for planned dates.",
         "Original label purge maintained; original imputation retained; this is not an approved prospective generator.",
         "No candidate-level output or invented settlement data persisted. Unsettled counts are diagnostic only."])
    dest=Path(out_dir)/"candidate-audit.json";dest.write_text(json.dumps(out,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("CANDIDATE_AUDIT_OK",hashlib.sha256(dest.read_bytes()).hexdigest(),flush=True)
    print(json.dumps(out,separators=(",",":")),flush=True)
    return out
