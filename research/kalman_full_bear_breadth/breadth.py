"""Frozen full Bear breadth and matched ticket-notional diagnostics, research only."""
from __future__ import annotations
import argparse, hashlib, json, subprocess, sys
from pathlib import Path
import numpy as np
import pandas as pd

SOURCE="06c66c0fea6de93eeb581ce856d648d24c0ff942"
DATA_DIGEST="4808dedf3b18883b0c1e3103b6760f5fcc51a1d5bd9def05b754558a06102436"
RESULT_DIGEST="2db1d9628ae6e4b9b7cdf76e60092efab4bb97a3ebdab1bdc1967151ce059d6d"
CORE="SPY QQQ QLD IWM AAPL MSFT AMZN GOOGL META NVDA AMD AVGO MU TSLA PLTR IONQ COIN MSTR JPM XOM".split()
ETFS=("SPY","QQQ","SMH")
EXCLUDE={"QLD","IONQ","COIN","MSTR"}
KEY=["symbol","signal_date","entry_date","exit_date"]
MODES=("MARKET_DATE","OLD_DATE","OLD_CAP3","FULL_DATE","FULL_CAP3","FULL_CAPACITY","FULL_RAW_LOTS")

def verify(root,n,expected):
    files={}
    for p in sorted(root.rglob("*")):
        if p.is_symlink(): raise ValueError("symlink")
        if p.is_file(): files[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    if len(files)!=n or hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=expected:
        raise ValueError("frozen member mismatch")

def keyframe(x):
    x=x.copy()
    for k in KEY[1:]: x[k]=pd.to_datetime(x[k]).dt.strftime("%Y-%m-%d")
    return x

def weight_sets(old,full,cap):
    return {"MARKET_DATE":np.ones(len(old),dtype=int),"OLD_DATE":(old>0).astype(int),"OLD_CAP3":np.minimum(old,3),
            "FULL_DATE":(full>0).astype(int),"FULL_CAP3":np.minimum(full,3),"FULL_CAPACITY":np.minimum(full,cap),"FULL_RAW_LOTS":full}

def weighted(net,w):
    if not len(net) or len(net)!=len(w) or not np.isfinite(net).all() or not np.isfinite(w).all() or (w<0).any() or w.sum()<=0:
        raise ValueError("bad weights")
    return float(np.dot(net,w)/w.sum())

def block_contrasts(net,weights,eligible,cal,episodes):
    # Include no-gate calendar sessions as zero numerator/denominator; identical date indices.
    p=cal.get_indexer(eligible)
    if (p<0).any(): raise ValueError("date alignment")
    x=np.zeros(len(cal));x[p]=net
    weights0={}
    for k,w in weights.items():
        z=np.zeros(len(cal));z[p]=w;weights0[k]=z
    contrasts=[("FULL_CAP3","MARKET_DATE"),("OLD_CAP3","MARKET_DATE"),
               ("FULL_CAP3","OLD_CAP3"),("FULL_DATE","MARKET_DATE")]
    rng=np.random.default_rng(42); draws={f"{a}-{b}":[] for a,b in contrasts}
    n=len(cal)
    for _ in range(10):
        idx=((rng.integers(n,size=(1000,int(np.ceil(n/20)),1))+np.arange(20))%n).reshape(1000,-1)[:,:n]
        xn=x[idx]
        means={}
        for k,w in weights0.items():
            v=w[idx];d=v.sum(axis=1);means[k]=np.divide((v*xn).sum(axis=1),d,out=np.full(len(d),np.nan),where=d>0)
        for a,b in contrasts: draws[f"{a}-{b}"].extend(means[a]-means[b])
    out={}
    for a,b in contrasts:
        key=f"{a}-{b}";z=np.asarray(draws[key]);z=z[np.isfinite(z)]
        drops=[]
        for ep in episodes:
            keep=~eligible.isin(ep)
            if weights[a][keep].sum() and weights[b][keep].sum():
                drops.append(weighted(net[keep],weights[a][keep])-weighted(net[keep],weights[b][keep]))
        out[key]={"delta":weighted(net,weights[a])-weighted(net,weights[b]),"valid_draws":len(z),
                  "p025_p50_p975":np.quantile(z,[.025,.5,.975]).tolist(),"nonpositive_frequency":float((z<=0).mean()),
                  "leave_gate_run_out":drops}
    return out

def run(root,prior_path=None):
    data=root/"data"; results=root/"results"; src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:
        raise ValueError("wrong source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():
        raise ValueError("source dirty")
    sys.path.insert(0,str(src/"research/kalman_daily20"))
    import train,portfolio,regime_challenger as bear
    market=data/"market";features=data/"features";ctx=train.context_frame(market)
    prices={s:train.load_bars(train.market_file(market,s))[["open","close"]] for s in CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    close_rows=0
    for s,px in prices.items():
        if s=="^VIX":continue
        lineage=pd.read_csv(results/"research/factor_lineage"/(s.lower()+".csv.gz"))
        if not np.array_equal(px.index.strftime("%Y-%m-%d"),lineage.session) or not np.allclose(px.close,lineage.daily20_adjusted_close,rtol=0,atol=1e-7):
            raise ValueError("lineage mismatch")
        close_rows+=len(px)
    sessions=portfolio.validate_sessions(prices);cal=sessions[:-4];state=portfolio.market_state(prices)
    if (len(prices),close_rows,len(sessions),str(sessions[-1].date()))!=(26,59150,727,"2026-11-23"):
        raise ValueError("coverage mismatch")
    coverage=[];panels=[];eligible_panels=[];old_replay=[]
    for s in CORE:
        frame=train.feature_frame(s,market,features,ctx,20.)
        parts=[]
        for year in (2024,2025,2026):
            model,test,fold=bear.fit_bear_year(frame,year)
            if model is None:raise ValueError("unexpected fit abstention")
            eligible=bear.bear_gate(test)&test.net_return.notna()
            q=test.loc[eligible&test.prob.ge(.6)].copy()
            coverage.append(dict(symbol=s,year=year,completed_label_rows=int(test.net_return.notna().sum()),
                bear_gate_rows=int(eligible.sum()),rule_qualified_rows=int((bear.rule_gate(test)&test.net_return.notna()).sum()),
                logistic_qualified_rows=len(q),bear_model_fit=True))
            e=test.loc[eligible].copy();e["symbol"]=s;eligible_panels.append(e)
            q["symbol"]=s;parts.append(q)
        p=pd.concat(parts);panels.append(p)
        old_replay.extend(dict(symbol=s,**r) for r in train.nonoverlap(p,"LOGISTIC"))
    old=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv")
    old=old[old.candidate_family.eq("BEAR_LOGISTIC")].copy()
    rebuilt=pd.DataFrame(old_replay)
    merged=keyframe(rebuilt).merge(keyframe(old),on=KEY,how="outer",validate="one_to_one",indicator=True)
    if len(merged)!=89 or not merged._merge.eq("both").all():raise ValueError("original keys")
    score_error=float((merged.probability_x-merged.probability_y).abs().max())
    label_error=float((merged.net_return_x-merged.net_return_y).abs().max())
    if score_error>2e-6 or label_error>1e-10:raise ValueError("original score")
    cv=pd.DataFrame(coverage)
    prior_cv=pd.read_csv(results/"research/regime_challenger/bear_model_coverage.csv")
    j=cv.merge(prior_cv,on=["symbol","year"],validate="one_to_one")
    if len(j)!=60 or any(not j[c+"_x"].eq(j[c+"_y"]).all() for c in cv.columns if c not in ("symbol","year")):
        raise ValueError("coverage parity")
    full=pd.concat(panels);all_eligible=pd.concat(eligible_panels)
    days=pd.DatetimeIndex(sorted(all_eligible.index.unique()))
    if (len(full),len(all_eligible),len(days),len(full.loc[~full.symbol.isin(EXCLUDE)]))!=(267,980,49,217):
        raise ValueError("full breadth coverage")
    if not all_eligible.groupby(level=0).size().eq(20).all() or not days.isin(cal).all():
        raise ValueError("eligible pool incomplete")
    full["signal_date"]=full.index;full["probability"]=full.prob;full["strategy"]="LOGISTIC";full["regime"]="BEAR"
    full=full.reset_index(drop=True);old["signal_date"]=pd.to_datetime(old.signal_date)
    if full.duplicated(["symbol","signal_date"]).any():raise ValueError("duplicate signal")
    idx={dt:i for i,dt in enumerate(sessions)}
    for r in full.itertuples():
        if r.entry_date!=sessions[idx[r.signal_date]+1] or r.exit_date!=sessions[idx[r.signal_date]+4]:
            raise ValueError("horizon mismatch")
    episodes=[];cur=[]
    for dt in cal:
        if dt in days:cur.append(dt)
        elif cur:episodes.append(cur);cur=[]
    if cur:episodes.append(cur)
    if len(episodes)!=6:raise ValueError("gate-run coverage")
    print("MODEL_PARITY",len(j),len(merged),score_error,len(full),len(days),flush=True)
    prior={}
    if prior_path:
        blob=Path(prior_path).read_bytes();p=json.loads(blob)
        if p["schema"]!="kalman-bear-intensity-v1" or p["new_holdout"] or p["source_finality_certified"]:
            raise ValueError("prior scope")
        prior={(r["cohort"],r["cap"],r["cost_bp"],r["etf"],r["mode"]):r for r in p["scenarios"]}
        if len(prior)!=360:raise ValueError("prior coverage")
        prior_sha=hashlib.sha256(blob).hexdigest()
    else:prior_sha=None
    rows=[];matched=[];stress={};counts={};checks=0;maxerr=0.
    old_metrics=pd.read_csv(results/"research/regime_challenger/regime_scenarios.csv")
    for cohort,exclude in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        o=old.loc[~old.symbol.isin(exclude)];f=full.loc[~full.symbol.isin(exclude)]
        oc=o.groupby("signal_date").size().reindex(days,fill_value=0).to_numpy(int)
        fc=f.groupby("signal_date").size().reindex(days,fill_value=0).to_numpy(int)
        if (oc>fc).any():raise ValueError("nonoverlap count greater than full")
        counts[cohort]={"old":len(o),"full":len(f),"old_days":int((oc>0).sum()),"full_days":int((fc>0).sum()),
                        "old_dist":{str(k):int(v) for k,v in pd.Series(oc).value_counts().sort_index().items()},
                        "full_dist":{str(k):int(v) for k,v in pd.Series(fc).value_counts().sort_index().items()},
                        "count_corr":float(np.corrcoef(oc,fc)[0,1])}
        oe=portfolio.prepared_events(o,prices,state,strategy="LOGISTIC",excluded=set())
        fe=portfolio.prepared_events(f,prices,state,strategy="LOGISTIC",excluded=set())
        for cap in (3,5):
            ws=weight_sets(oc,fc,cap)
            def date_lots(w):
                out=[]
                for dt,n in zip(days,w):
                    trend,vol,lead=portfolio.classify_state(state.loc[dt])
                    for k in range(int(n)):
                        out.append(dict(symbol=f"LOT_{dt.date()}_{k}",signal_date=dt,entry_date=sessions[idx[dt]+1],
                            exit_date=sessions[idx[dt]+4],priority=0.,signal_regime=trend,
                            signal_volatility=vol,signal_tech_leadership=lead))
                return out
            arms={k:date_lots(w) for k,w in ws.items() if k!="FULL_RAW_LOTS"};arms["FULL_RAW_LOTS"]=fe
            for cost in (20,40,80):
                def add(ev,name,etf=None):
                    px=prices if etf is None else {**prices,**{r["symbol"]:prices[etf] for r in ev}}
                    c,h,skip=portfolio.simulate(ev,px,sessions,strategy=name,cohort=cohort,max_positions=cap,
                                                  allocation=1./cap,round_trip_cost_bps=cost)
                    if c.cash.lt(-1e-6).any() or c.active_positions.gt(cap).any() or c.active_positions.iloc[-1]:
                        raise ValueError("cash cap")
                    if abs(float(h.net_pnl.sum() if len(h) else 0)-(c.equity.iloc[-1]-100000))>1e-5:
                        raise ValueError("pnl reconciliation")
                    m=portfolio.performance(c)
                    rows.append(dict(cohort=cohort,cap=cap,cost_bp=cost,etf=etf or "STOCKS",mode=name,
                                     candidates=len(ev),fills=len(h),skips=skip,**m))
                    return c,h,m
                stock_old,old_f,om=add(oe,"OLD_STOCK_LOTS")
                stock_full,full_f,fm=add(fe,"FULL_STOCK_LOTS")
                if cap==5 and cost in (20,40):
                    r=old_metrics.loc[old_metrics.scenario.eq(f"BEAR_LOGISTIC_ONLY__{cohort}__POS5__COST{cost}BP")]
                    if len(r)!=1 or abs(float(r.total_return.iloc[0])-om["total_return"])>1e-10 or int(r.executed_trades.iloc[0])!=len(old_f):
                        raise ValueError("archive portfolio parity")
                for etf in ETFS:
                    net=np.array([prices[etf].at[sessions[idx[dt]+4],"close"]/prices[etf].at[sessions[idx[dt]+1],"open"]*(1-cost/20000)/(1+cost/20000)-1 for dt in days])
                    for name,ev in arms.items():
                        c,h,m=add(ev,name,etf)
                        if name=="FULL_RAW_LOTS":
                            k=lambda x:set(map(tuple,keyframe(x)[KEY].itertuples(index=False,name=None)))
                            rows[-1]["matched_full_stock_fill_keys"]=(k(h)==k(full_f))
                        if name in ("MARKET_DATE","OLD_DATE","OLD_CAP3") and prior:
                            oldname={"MARKET_DATE":"MARKET_DATE","OLD_DATE":"SIGNAL_DATE","OLD_CAP3":"COUNT_WEIGHTED"}[name]
                            ref=prior[(cohort,cap,cost,etf,oldname)]
                            err=max(abs(m[k]-ref[k]) for k in ("total_return","max_close_drawdown","average_gross_exposure"))
                            if err>1e-10 or len(h)!=ref["fills"]:raise ValueError("1281 parity")
                            checks+=1;maxerr=max(maxerr,err)
                        w=ws[name]
                        matched.append(dict(cohort=cohort,cap=cap,cost_bp=cost,etf=etf,mode=name,
                                            unit_weighted_net=weighted(net,w),ticket_count=int(w.sum()),active_dates=int((w>0).sum())))
                    if (cohort,cap,cost)==("EXCLUDE_HIGH_RISK",5,20):
                        stress[etf]=block_contrasts(net,ws,days,cal,episodes)
        print("COHORT_DONE",cohort,counts[cohort],flush=True)
    if len(rows)!=276 or len(matched)!=252 or (prior and checks!=108):raise ValueError("scenario count")
    return dict(schema="kalman-full-bear-breadth-v1",research_only=True,approved_live=False,new_holdout=False,production_writes=False,
                source_finality_certified=False,source_sha=SOURCE,member_digests=[DATA_DIGEST,RESULT_DIGEST],
                model_folds=len(j),original_replay_count=len(merged),score_error=score_error,label_error=label_error,
                eligible_pool=len(all_eligible),full_candidates=len(full),sessions=len(sessions),gate_dates=len(days),
                prior_sha256=prior_sha,prior_parity=checks,prior_max_error=maxerr,counts=counts,scenarios=rows,
                matched_ticket_notional=matched,stress=stress,
                limitations=["Historical and previously inspected; no new holdout or source/PIT certification.",
                "Matched ticket-notional diagnostic normalizes weights across complete observed sample; not executable, not portfolio return.",
                "Weights use only signal-date raw counts, but normalization is retrospective. No cash constraint in diagnostic.",
                "Actual cash ledger arms have varying realized exposure; full raw overlapping signals obey simulator holds and cap.",
                "Source universe is fixed; missing prices and original provider-row lag are inherited. Overlapping horizons and sparse gate runs."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",required=True);p.add_argument("--out",required=True);p.add_argument("--prior")
    a=p.parse_args();r=run(Path(a.root),a.prior)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("FULL_BREADTH_REPLAY_OK",len(r["scenarios"]),len(r["matched_ticket_notional"]),r["prior_parity"],r["prior_max_error"],flush=True)
