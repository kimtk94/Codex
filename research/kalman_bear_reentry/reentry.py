"""Frozen Bear reentry cooldown and repeated signal attribution. Research only."""
from __future__ import annotations
import argparse, hashlib, json, subprocess, sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kalman_full_bear_breadth"))
from breadth import verify,keyframe,SOURCE,DATA_DIGEST,RESULT_DIGEST,CORE,ETFS,EXCLUDE,KEY
GAPS=(0,1,2,3,5,10)
MODES=("RAW",)+tuple("GAP"+str(g) for g in GAPS)+("STREAK_FIRST",)

def select_candidates(rows,sessions,gap):
    """Signal index >= prior retained candidate exit index + gap.
    Gap 0 permits a signal on the prior exit close, gap 1 is original.
    This is candidate-level spacing, not based on actual filled trades.
    """
    if gap<0:raise ValueError("negative gap")
    idx={dt:i for i,dt in enumerate(sessions)}
    selected=[]
    for _,g in rows.groupby("symbol",sort=True):
        last=-10**9
        for r in g.sort_values("signal_date").itertuples():
            i,j=idx[r.signal_date],idx[r.exit_date]
            if j!=i+4:raise ValueError("horizon")
            if i>=last+gap:
                selected.append(r.Index);last=j
    return rows.loc[selected].copy()

def streak_first(rows,sessions):
    idx={dt:i for i,dt in enumerate(sessions)}
    keep=[]
    for _,g in rows.groupby("symbol",sort=True):
        last=-10**9
        for r in g.sort_values("signal_date").itertuples():
            i=idx[r.signal_date]
            if i!=last+1:keep.append(r.Index)
            last=i
    return rows.loc[keep].copy()

def describe(net,mask):
    x=net[mask]
    return dict(n=int(len(x)),mean=float(x.mean()) if len(x) else None,
                median=float(np.median(x)) if len(x) else None,
                win=float(np.mean(x>0)) if len(x) else None,
                severe=int((x<=-.05).sum()))

def paired_difference(rows,net,a,b,sessions):
    # all same-date signals resampled together; no independence of overlapping labels.
    idx=sessions.get_indexer(rows.signal_date)
    if (idx<0).any():raise ValueError("missing dates")
    n=len(sessions)
    num=[];den=[]
    for mask in (a,b):
        mask=np.asarray(mask,dtype=bool)
        num.append(np.bincount(idx[mask],weights=net[mask],minlength=n))
        den.append(np.bincount(idx[mask],minlength=n))
    rng=np.random.default_rng(42);delta=[]
    for _ in range(10):
        j=((rng.integers(n,size=(1000,int(np.ceil(n/20)),1))+np.arange(20))%n).reshape(1000,-1)[:,:n]
        vals=[]
        for u,v in zip(num,den):
            s=v[j].sum(axis=1)
            vals.append(np.divide(u[j].sum(axis=1),s,out=np.full(len(s),np.nan),where=s>0))
        delta.extend(vals[0]-vals[1])
    z=np.asarray(delta);z=z[np.isfinite(z)]
    both=[]
    t=pd.DataFrame({"d":rows.signal_date,"r":net,"a":a,"b":b})
    for _,g in t.groupby("d"):
        if g.a.any() and g.b.any():both.append(g.loc[g.a,"r"].mean()-g.loc[g.b,"r"].mean())
    return dict(delta=float(net[a].mean()-net[b].mean()),valid=int(len(z)),
                p025_p50_p975=np.quantile(z,[.025,.5,.975]).tolist(),nonpositive=float((z<=0).mean()),
                matched_dates=len(both),same_date_mean_difference=float(np.mean(both)) if both else None)

def run(root,prior_path):
    data=root/"data"; results=root/"results"; src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:
        raise ValueError("wrong source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():
        raise ValueError("dirty original")
    sys.path.insert(0,str(src/"research/kalman_daily20"))
    import train,portfolio,regime_challenger as bear
    market=data/"market";features=data/"features";ctx=train.context_frame(market)
    prices={s:train.load_bars(train.market_file(market,s))[["open","close"]] for s in CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    nr=0
    for s,px in prices.items():
        if s=="^VIX":continue
        f=pd.read_csv(results/"research/factor_lineage"/(s.lower()+".csv.gz"))
        if not np.array_equal(px.index.strftime("%Y-%m-%d"),f.session) or not np.allclose(px.close,f.daily20_adjusted_close,rtol=0,atol=1e-7):
            raise ValueError("lineage")
        nr+=len(px)
    sessions=portfolio.validate_sessions(prices);cal=sessions[:-4];state=portfolio.market_state(prices)
    if (len(prices),nr,len(sessions),str(sessions[-1].date()))!=(26,59150,727,"2026-11-23"):raise ValueError("price coverage")
    panels=[];eligible=[];coverage=[]
    for s in CORE:
        frame=train.feature_frame(s,market,features,ctx,20.)
        for y in (2024,2025,2026):
            model,test,_=bear.fit_bear_year(frame,y)
            if model is None:raise ValueError("model abstention")
            ok=bear.bear_gate(test)&test.net_return.notna()
            q=test.loc[ok&test.prob.ge(.6)].copy()
            coverage.append(dict(symbol=s,year=y,completed_label_rows=int(test.net_return.notna().sum()),
                bear_gate_rows=int(ok.sum()),rule_qualified_rows=int((bear.rule_gate(test)&test.net_return.notna()).sum()),
                logistic_qualified_rows=len(q),bear_model_fit=True))
            t=test.loc[ok].copy();t["symbol"]=s;eligible.append(t)
            q["symbol"]=s;q["signal_date"]=q.index;q["probability"]=q.prob;q["strategy"]="LOGISTIC";q["regime"]="BEAR"
            panels.append(q)
    cv=pd.DataFrame(coverage);origcv=pd.read_csv(results/"research/regime_challenger/bear_model_coverage.csv")
    j=cv.merge(origcv,on=["symbol","year"],validate="one_to_one")
    if len(j)!=60 or any(not j[c+"_x"].eq(j[c+"_y"]).all() for c in cv.columns if c not in ("symbol","year")):raise ValueError("coverage")
    full=pd.concat(panels,ignore_index=True);e=pd.concat(eligible)
    if (len(full),len(e),e.index.nunique(),len(full.loc[~full.symbol.isin(EXCLUDE)]))!=(267,980,49,217):raise ValueError("breadth")
    if full.duplicated(["symbol","signal_date"]).any():raise ValueError("duplicate signal")
    old=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");old=old[old.candidate_family.eq("BEAR_LOGISTIC")]
    gap1=select_candidates(full,sessions,1)
    joined=keyframe(gap1).merge(keyframe(old),on=KEY,how="outer",validate="one_to_one",indicator=True)
    score_error=float((joined.probability_x-joined.probability_y).abs().max());label_error=float((joined.net_return_x-joined.net_return_y).abs().max())
    if len(joined)!=89 or not joined._merge.eq("both").all() or score_error>2e-6 or label_error>1e-10:raise ValueError("original nonoverlap parity")
    prior_bytes=Path(prior_path).read_bytes();prior=json.loads(prior_bytes)
    if prior["schema"]!="kalman-full-bear-breadth-v1" or prior["source_finality_certified"] or prior["new_holdout"]:raise ValueError("prior scope")
    ref={(r["cohort"],r["cap"],r["cost_bp"],r["etf"],r["mode"]):r for r in prior["scenarios"]}
    if len(ref)!=276:raise ValueError("prior count")
    print("MODEL_PARITY",len(j),len(joined),score_error,label_error,flush=True)
    results_out=[];profiles={};stress={};parity=0;maxerr=0.
    for cohort,exclude in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        f=full.loc[~full.symbol.isin(exclude)].copy().reset_index(drop=True)
        subsets={"RAW":f,**{"GAP"+str(g):select_candidates(f,sessions,g) for g in GAPS},"STREAK_FIRST":streak_first(f,sessions)}
        masks={k:f.index.isin(v.index) for k,v in subsets.items()}
        raw=f.gross_return.to_numpy()
        # Keep the archived candidate label convention distinct from symmetric fill friction.
        net=raw-.002
        profiles[cohort]={"candidate_counts":{k:len(v) for k,v in subsets.items()},
                          "candidate_dates":{k:int(v.signal_date.nunique()) for k,v in subsets.items()},
                          "streak_first":describe(net,masks["STREAK_FIRST"]),
                          "streak_repeat":describe(net,~masks["STREAK_FIRST"]),
                          "original_retained":describe(net,masks["GAP1"]),
                          "original_blocked":describe(net,~masks["GAP1"])}
        stress[cohort]={"retained_minus_blocked":paired_difference(f,net,masks["GAP1"],~masks["GAP1"],cal),
                        "streak_first_minus_repeat":paired_difference(f,net,masks["STREAK_FIRST"],~masks["STREAK_FIRST"],cal)}
        ev={k:portfolio.prepared_events(v,prices,state,strategy="LOGISTIC",excluded=set()) for k,v in subsets.items()}
        for cap in (3,5):
            for cost in (20,40,80):
                for mode in MODES:
                    keys=None
                    for etf in ("STOCKS",*ETFS):
                        events=ev[mode];px=prices if etf=="STOCKS" else {**prices,**{r["symbol"]:prices[etf] for r in events}}
                        c,h,skip=portfolio.simulate(events,px,sessions,strategy=mode,cohort=cohort,max_positions=cap,allocation=1/cap,round_trip_cost_bps=cost)
                        if c.cash.lt(-1e-6).any() or c.active_positions.gt(cap).any() or c.active_positions.iloc[-1]:raise ValueError("cash capacity")
                        if abs(float(h.net_pnl.sum() if len(h) else 0)-(c.equity.iloc[-1]-100000))>1e-5:raise ValueError("pnl")
                        m=portfolio.performance(c)
                        k=set(map(tuple,keyframe(h)[KEY].itertuples(index=False,name=None))) if len(h) else set()
                        if etf=="STOCKS":keys=k
                        results_out.append(dict(cohort=cohort,cap=cap,cost_bp=cost,etf=etf,mode=mode,
                            candidates=len(events),fills=len(h),skips=skip,matched_stock_fill_keys=k==keys,**m))
                        oldmode=({("RAW","STOCKS"):"FULL_STOCK_LOTS",("GAP1","STOCKS"):"OLD_STOCK_LOTS"}.get((mode,etf))
                                 or ("FULL_RAW_LOTS" if mode=="RAW" and etf in ETFS else None))
                        if oldmode:
                            r=ref[(cohort,cap,cost,etf,oldmode)]
                            err=max(abs(m[c]-r[c]) for c in ("total_return","max_close_drawdown","average_gross_exposure"))
                            if err>1e-10 or len(h)!=r["fills"]:raise ValueError("prior replay")
                            parity+=1;maxerr=max(maxerr,err)
        print("COHORT_DONE",cohort,profiles[cohort],flush=True)
    if len(results_out)!=384 or parity!=60:raise ValueError("scenario count")
    return dict(schema="kalman-bear-reentry-v1",research_only=True,approved_live=False,production_writes=False,new_holdout=False,
                source_finality_certified=False,source_sha=SOURCE,member_digests=[DATA_DIGEST,RESULT_DIGEST],
                prior_sha256=hashlib.sha256(prior_bytes).hexdigest(),model_folds=60,original_keys=89,score_error=score_error,
                label_error=label_error,eligible_pool=980,full_candidates=267,sessions=727,gate_dates=49,
                prior_parity=parity,prior_max_error=maxerr,profiles=profiles,stress=stress,scenarios=results_out,
                limitations=["Fixed exploratory variants on previously inspected history; no independent holdout or threshold selection.",
                             "Gap counts sessions after prior retained candidate exit, not actual portfolio fills.",
                             "First streak refers to consecutive qualifying market-session signals for each symbol.",
                             "Trade labels use gross minus 20bp; portfolio cash replay uses symmetric friction.",
                             "Paired ETF cash ledgers preserve source-symbol identity, not exact exposure; matched fill keys are reported.",
                             "Overlapping label horizons and sparse bear episodes; bootstrap descriptive, not causal."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();r=run(Path(a.root),a.prior)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("REENTRY_REPLAY_OK",len(r["scenarios"]),r["prior_parity"],r["prior_max_error"],flush=True)
