"""Frozen KALMAN attribution, identical-ticket ETF diagnostics and fixed omissions."""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kalman_bull_risk_budget"))
from risk_budget import (SOURCE,DATA_DIGEST,RESULT_DIGEST,CORE,EXCLUDE,KEY,SEMI,
    verify,bull_gate,split_panel,fit_predict,select_gap1,fillkeys,paired_boot,
    cost_gate,vol_scale,simulate,row_metrics)

POLICIES=("ORIGINAL","EV","HALF_BULL","COST_VOL_BULL")
ETFS=("SPY","QQQ","SMH")
OMISSIONS=("NO_SEMI4","NO_2024","NO_2025","NO_2026")
PRIOR_SHA="26d798415ab082227e14187bfaefc0800d21c80a0767954abf1515f989651c2d"

def omit(events,kind):
    if kind=="NO_SEMI4":return [r for r in events if r["symbol"] not in SEMI]
    if kind in ("NO_2024","NO_2025","NO_2026"):
        return [r for r in events if r["signal_date"].year!=int(kind[3:])]
    raise ValueError("unknown omission")

def attribution(h,terminal):
    if not len(h):return dict(fills=0,net=0.,gross_profit=0.,gross_loss=0.,
        semi_net=0.,semi_positive_share=0.,top4_positive_share=0.,symbols={},signal_years={},regimes={})
    p=h.net_pnl;pos=float(p.clip(lower=0).sum());loss=float(-p.clip(upper=0).sum())
    net=float(p.sum())
    if abs(net-terminal)>1e-5:raise ValueError("attribution reconciliation")
    symbol={}
    for s,g in h.groupby("symbol"):
        symbol[s]={"fills":len(g),"net":float(g.net_pnl.sum()),"positive":float(g.net_pnl.clip(lower=0).sum()),
                   "loss":float(-g.net_pnl.clip(upper=0).sum()),"entry_notional":float(g.entry_notional.sum())}
    semi=h.symbol.isin(SEMI)
    years={str(y):{"fills":len(g),"net":float(g.net_pnl.sum())} for y,g in h.groupby(h.signal_date.dt.year)}
    regimes={str(y):{"fills":len(g),"net":float(g.net_pnl.sum())} for y,g in h.groupby("signal_regime")}
    top4=sum(sorted((v["positive"] for v in symbol.values()),reverse=True)[:4])
    return dict(fills=len(h),net=net,gross_profit=pos,gross_loss=loss,
        semi_net=float(p[semi].sum()),semi_positive_share=float(p[semi].clip(lower=0).sum()/pos) if pos else 0.,
        top4_positive_share=float(top4/pos) if pos else 0.,symbols=symbol,signal_years=years,regimes=regimes)

def matched_tickets(h,prices,etf,cost):
    """Same actual stock fill dates, holding horizons, entry dollars and nominal friction.
    Counterfactual ETF lot PnL only, not an independently funded cash ledger.
    """
    if not len(h):raise ValueError("empty source fills")
    op=prices[etf].open.reindex(pd.DatetimeIndex(h.entry_date)).to_numpy()
    cl=prices[etf].close.reindex(pd.DatetimeIndex(h.exit_date)).to_numpy()
    spend=h.entry_notional.to_numpy(float);half=cost/20000.
    if not (np.isfinite(op).all() and np.isfinite(cl).all() and np.isfinite(spend).all()
            and (op>0).all() and (cl>0).all() and (spend>0).all()):
        raise ValueError("matched prices/notional")
    qty=spend/(op*(1+half));pnl=qty*cl*(1-half)-spend
    source=h.net_pnl.to_numpy(float);delta=source-pnl
    by_year={}
    for y in sorted(h.signal_date.dt.year.unique()):
        ok=h.signal_date.dt.year.eq(y).to_numpy()
        by_year[str(y)]=dict(n=int(ok.sum()),stock=float(source[ok].sum()),etf=float(pnl[ok].sum()),excess=float(delta[ok].sum()))
    return dict(fills=len(h),entry_notional=float(spend.sum()),stock_pnl=float(source.sum()),etf_pnl=float(pnl.sum()),
        stock_minus_etf=float(delta.sum()),stock_net_per_ticket_dollar=float(source.sum()/spend.sum()),
        etf_net_per_ticket_dollar=float(pnl.sum()/spend.sum()),
        etf_fees=float((qty*(op+cl)*half).sum()),by_signal_year=by_year,
        explanatory_only=True)

def run(root,prior_path,prior_sha):
    data=root/"data";results=root/"results";src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    b=Path(prior_path).read_bytes()
    if hashlib.sha256(b).hexdigest()!=prior_sha:raise ValueError("prior hash")
    prior=json.loads(b)
    if prior["schema"]!="kalman-bull-risk-budget-v1" or prior["source_finality_certified"] or prior["new_holdout"] or prior["approved_live"]:raise ValueError("prior scope")
    ref={(r["cohort"],r["cap"],r["cost_bp"],r["mode"]):r for r in prior["scenarios"]}
    if len(ref)!=120:raise ValueError("prior count")
    sys.path.insert(0,str(src/"research/kalman_daily20"))
    import train,portfolio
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
    marks={s:p.reindex(sessions).to_numpy(float) for s,p in prices.items()}
    panels=[];oos=[];folds=0
    for s in CORE:
        f=train.feature_frame(s,market,features,ctx,20.)
        x=f.copy();x["symbol"]=s;x["signal_date"]=x.index;panels.append(x)
        for y in (2024,2025,2026):
            model,test,_=train.model_year(f,y)
            if model is None:raise ValueError("abstention")
            folds+=1;q=test.loc[bull_gate(test)].copy()
            q["symbol"]=s;q["signal_date"]=q.index;q["probability"]=q.prob;q["strategy"]="LOGISTIC";q["regime"]="BULL";oos.append(q)
    panel=pd.concat(panels,ignore_index=True);e=pd.concat(oos,ignore_index=True)
    if (folds,len(e),int(e.probability.ge(.6).sum()))!=(60,13120,1200):raise ValueError("coverage")
    old=pd.read_csv(results/"research/oos_trades.csv");old=old.loc[old.strategy.eq("LOGISTIC")]
    bear=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");bear=bear.loc[bear.candidate_family.eq("BEAR_LOGISTIC")]
    if len(old)!=439 or len(bear)!=89:raise ValueError("archive candidates")
    rows=[];matched=[];attributions=[];stress={};training=[];audit=0;maxerr=0.;same_keys=0
    for cohort,ex in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        p=panel.loc[~panel.symbol.isin(ex)].copy();ep=e.loc[~e.symbol.isin(ex)].copy().reset_index(drop=True)
        ep["ev"]=np.nan;ep["vol_scale"]=np.nan
        for y in (2024,2025,2026):
            tr,te=split_panel(p,y);pred=fit_predict(tr,te,train.COLUMNS)
            med=float(tr.loc[tr.natr14.gt(0),"natr14"].median())
            x=pd.concat([te[["symbol","signal_date"]],pred[["ev"]]],axis=1)
            x["vol_scale"]=[vol_scale(z,med) for z in te.natr14]
            m=ep.loc[ep.signal_date.dt.year.eq(y),["symbol","signal_date"]].merge(x,on=["symbol","signal_date"],validate="one_to_one",how="left")
            if len(m)!=len(te) or m[["ev","vol_scale"]].isna().any().any():raise ValueError("join")
            ep.loc[ep.signal_date.dt.year.eq(y),["ev","vol_scale"]]=m[["ev","vol_scale"]].to_numpy()
            training.append(dict(cohort=cohort,year=y,train_rows=len(tr),test_rows=len(te),max_train_exit=str(tr.exit_date.max().date())))
        if not np.isfinite(ep[["ev","vol_scale"]]).all().all():raise ValueError("prediction coverage")
        orig=portfolio.prepared_events(old,prices,state,strategy="LOGISTIC",excluded=ex)
        be=portfolio.prepared_events(bear,prices,state,strategy="LOGISTIC",excluded=ex)
        def bull_events(f,kind):
            f=select_gap1(f,sessions);v=portfolio.prepared_events(f,prices,state,strategy="LOGISTIC",excluded=set())
            lookup={(r.symbol,r.signal_date):r for r in f.itertuples()}
            return [{**r,"priority":float(lookup[(r["symbol"],r["signal_date"])].ev),
                     "scale":float(lookup[(r["symbol"],r["signal_date"])].vol_scale) if kind=="VOL" else (.5 if kind=="HALF" else 1.)} for r in v]
        ev=bull_events(ep.loc[cost_gate(ep.ev,20)],"FULL")
        half=bull_events(ep.loc[cost_gate(ep.ev,20)],"HALF")
        print("COHORT_INPUTS",cohort,len(ep),len(orig),len(ev),len(be),flush=True)
        for cap in (3,5):
            for cost in (20,40,80):
                cv=bull_events(ep.loc[cost_gate(ep.ev,cost)],"VOL")
                arms={"ORIGINAL":orig+be,"EV":ev+be,"HALF_BULL":half+be,"COST_VOL_BULL":cv+be}
                for mode,events in arms.items():
                    c,h,sk=simulate(events,marks,sessions,cap,cost)
                    m=portfolio.performance(c)
                    base=dict(cohort=cohort,cap=cap,cost_bp=cost,mode=mode)
                    rows.append(dict(**base,arm="STOCKS",candidates=len(events),fills=len(h),skips=sk,**m,**row_metrics(c,h)))
                    r=ref[(cohort,cap,cost,mode)]
                    err=max(abs(m[k]-r[k]) for k in ("total_return","max_close_drawdown","average_gross_exposure"))
                    if err>1e-10 or len(h)!=r["fills"]:raise ValueError("prior parity")
                    audit+=1;maxerr=max(maxerr,err)
                    attributions.append(dict(**base,**attribution(h,float(c.equity.iloc[-1]-100000))))
                    for etf in ETFS:
                        pm={**marks,**{v["symbol"]:marks[etf] for v in events}}
                        z,zh,zsk=simulate(events,pm,sessions,cap,cost)
                        keys=fillkeys(h)==fillkeys(zh);same_keys+=int(keys)
                        # Preserve source identity for lots. No sector exposure statistic for ETF assets.
                        met=row_metrics(z,zh);met.pop("semi_share")
                        rows.append(dict(**base,arm=etf,candidates=len(events),fills=len(zh),matched_stock_fill_keys=keys,
                                         skips=zsk,**portfolio.performance(z),**met))
                        matched.append(dict(**base,etf=etf,**matched_tickets(h,prices,etf,cost)))
                        if (cohort,cap,cost)==("EXCLUDE_HIGH_RISK",5,20) and etf=="SMH":
                            stress[mode+"_STOCKS_minus_SMH"]=paired_boot(c,z)
                    for kind in OMISSIONS:
                        v=omit(events,kind);z,zh,zsk=simulate(v,marks,sessions,cap,cost)
                        rows.append(dict(**base,arm=kind,candidates=len(v),fills=len(zh),skips=zsk,
                                         **portfolio.performance(z),**row_metrics(z,zh)))
        print("COHORT_DONE",cohort,len(rows),flush=True)
    if (len(rows),len(matched),len(attributions),audit,len(training),len(stress))!=(384,144,48,48,6,4):raise ValueError("scenario count")
    return dict(schema="kalman-frozen-strategy-attribution-v1",research_only=True,approved_live=False,
        production_writes=False,new_holdout=False,source_finality_certified=False,source_sha=SOURCE,
        member_digests=[DATA_DIGEST,RESULT_DIGEST],prior_sha256=prior_sha,original_folds=folds,sessions=727,
        training=training,prior_parity=audit,prior_max_error=maxerr,etf_fill_key_matches=same_keys,
        scenarios=rows,matched_tickets=matched,attributions=attributions,stress=stress,
        limitations=["Previously inspected fixed universe, adjusted-source/PIT/listing HOLD; no prospective holdout.",
            "Independent ETF cash replays use original source symbols as lot identities; amounts and realized risk may differ.",
            "Matched ticket diagnostics use actual source stock entry notionals, dates, holding periods and symmetric costs; not a funded ETF portfolio or identical volatility.",
            "Symbol and signal-year PnL attribution sums actual nominal realized dollars; compounded annual returns are separate.",
            "Omissions remove signals before replay, do not retrain models, and do not establish causality; NO_SEMI4 concerns four fixed symbols only.",
            "Cost-vol policy changes admission across assumed costs; no new threshold or deployment selection. Paired historical resampling descriptive."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    p.add_argument("--prior-sha",default=PRIOR_SHA)
    a=p.parse_args();r=run(Path(a.root),a.prior,a.prior_sha)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("STRATEGY_ATTRIBUTION_OK",len(r["scenarios"]),len(r["matched_tickets"]),r["prior_parity"],r["prior_max_error"],r["etf_fill_key_matches"],flush=True)
