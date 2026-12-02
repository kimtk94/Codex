"""Frozen Bull EV risk-budget comparisons. Research only; no live data."""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kalman_bull_expected_return"))
from bull_expected import (SOURCE,DATA_DIGEST,RESULT_DIGEST,CORE,EXCLUDE,KEY,verify,bull_gate,
                           split_panel,fit_predict,select_gap1,fillkeys,paired_boot)
PRIOR_SHA="e30ae3af0cc5ec8caeea9322eab89d6aa8ac6cf1d23a3709ee0a7eade13a7b6e"
SEMI={"NVDA","AMD","AVGO","MU"}
MODES=("ORIGINAL","EV","HALF_ALL","HALF_BULL","VOL_BULL","COST_BULL",
       "COST_VOL_BULL","SEMI_CAP_BULL","COST_VOL_SEMI_BULL","MATCH_EXPOSURE_DIAGNOSTIC")

def cost_gate(pred,cost):
    # Predictions use 20bp labels; extra nominal friction is subtracted, not re-fitted.
    return pred.gt(max(0.,(cost-20)/10000.))

def vol_scale(natr,prior_median):
    if not np.isfinite(natr) or natr<=0 or not np.isfinite(prior_median) or prior_median<=0:
        raise ValueError("invalid asof volatility")
    return min(1.,prior_median/natr)

def simulate(events,marks,sessions,cap,cost,global_scale=1.,semi_cap=None):
    if not 0<global_scale<=1 or cap<1:raise ValueError("risk budget")
    if semi_cap is not None and not 0<semi_cap<=cap:raise ValueError("semi cap")
    ix={d:i for i,d in enumerate(sessions)};by={}
    for r in events:
        s,a,b=(ix[r[k]] for k in KEY[1:])
        scale=float(r.get("scale",1.))
        if not s+1==a or b!=s+4 or not 0<scale<=1:raise ValueError("event")
        by.setdefault(a,[]).append((r["symbol"],s,b,r["priority"],scale,r["signal_regime"]))
    for v in by.values():v.sort(key=lambda x:(-x[3],x[0]))
    initial=100000.;cash=initial;holds={};fills=[];rows=[];half=cost/20000.
    skip={"already_held":0,"max_positions":0,"insufficient_cash":0,"semi_cap":0}
    for i,dt in enumerate(sessions):
        marked=cash
        for s,p in holds.items():
            op=marks[s][i,0]
            if not np.isfinite(op) or op<=0:raise ValueError("held open")
            marked+=p["qty"]*op
        for s,signal,b,priority,scale,regime in by.get(i,[]):
            if s in holds:skip["already_held"]+=1;continue
            if len(holds)>=cap:skip["max_positions"]+=1;continue
            if semi_cap is not None and regime=="BULL" and s in SEMI and sum(k in SEMI for k in holds)>=semi_cap:
                skip["semi_cap"]+=1;continue
            op=marks[s][i,0]
            if not np.isfinite(op) or op<=0:raise ValueError("entry open")
            spend=min(marked/cap*scale*global_scale,cash)
            if spend<=initial*1e-8:skip["insufficient_cash"]+=1;continue
            qty=spend/(op*(1+half));cash-=spend
            holds[s]=dict(qty=qty,spend=spend,signal=signal,entry=i,exit=b,regime=regime,
                          entry_fee=qty*op*half)
        for s,p in list(holds.items()):
            if p["exit"]!=i:continue
            cl=marks[s][i,1]
            if not np.isfinite(cl) or cl<=0:raise ValueError("exit close")
            sale=cl*(1-half)*p["qty"];cash+=sale;pnl=sale-p["spend"]
            fills.append(dict(symbol=s,signal_date=sessions[p["signal"]],entry_date=sessions[p["entry"]],
                              exit_date=dt,entry_notional=p["spend"],net_pnl=pnl,realized_return=pnl/p["spend"],
                              signal_regime=p["regime"],fees=p["entry_fee"]+p["qty"]*cl*half))
            del holds[s]
        value=semi=0.
        for s,p in holds.items():
            cl=marks[s][i,1]
            if not np.isfinite(cl) or cl<=0:raise ValueError("held close")
            v=p["qty"]*cl;value+=v
            if s in SEMI:semi+=v
        eq=cash+value
        if not np.isfinite(eq) or eq<=0 or cash<-1e-6 or len(holds)>cap:raise ValueError("cash/cap")
        rows.append((eq,cash,value,value/eq,len(holds),semi/eq))
    c=pd.DataFrame(rows,index=sessions,columns=["equity","cash","invested_market_value","gross_exposure","active_positions","semi_exposure"])
    c["daily_return"]=c.equity.pct_change(fill_method=None).fillna(c.equity.iloc[0]/initial-1.)
    c["drawdown"]=c.equity/np.maximum.accumulate(np.maximum(c.equity,initial))-1.
    h=pd.DataFrame(fills)
    if len(holds) or abs(float(h.net_pnl.sum() if len(h) else 0)-(c.equity.iloc[-1]-initial))>1e-5:raise ValueError("terminal")
    return c,h,skip

def compare(c,h,old,oldh):
    if not c.index.equals(old.index) or fillkeys(h)!=fillkeys(oldh):raise ValueError("keys")
    err=float((c.equity-old.equity).abs().max())
    if len(h):
        a=h.copy();b=oldh.copy()
        for k in KEY[1:]:a[k]=pd.to_datetime(a[k]);b[k]=pd.to_datetime(b[k])
        j=a.merge(b,on=KEY,validate="one_to_one")
        err=max(err,float((j.net_pnl_x-j.net_pnl_y).abs().max()))
    if err>1e-6 or not c.active_positions.eq(old.active_positions).all():raise ValueError("original ledger")
    return err

def exposure_match(ev,marks,sessions,cap,cost,target):
    # Outcome-dependent retrospective calibration, never a deployable policy.
    lo,hi=1e-5,1.
    a=simulate(ev,marks,sessions,cap,cost,lo)
    b=simulate(ev,marks,sessions,cap,cost,hi)
    if not a[0].gross_exposure.mean()<=target<=b[0].gross_exposure.mean():
        raise ValueError("exposure not bracketed")
    best=None
    for _ in range(30):
        scale=(lo+hi)/2
        c,h,sk=simulate(ev,marks,sessions,cap,cost,scale)
        err=float(c.gross_exposure.mean()-target)
        if best is None or abs(err)<abs(best[-1]):best=(c,h,sk,scale,err)
        if abs(err)<1e-7:break
        if err>0:hi=scale
        else:lo=scale
    if abs(best[-1])>1e-6:raise ValueError("match error")
    return best

def row_metrics(c,h):
    semi_share=float(c.semi_exposure.sum()/c.gross_exposure.sum()) if c.gross_exposure.sum()>0 else 0.
    if not len(h):return dict(fees=0.,turnover=0.,semi_share=semi_share,severe=0,bull_fills=0,bear_fills=0)
    return dict(fees=float(h.fees.sum()),turnover=float(h.entry_notional.sum()/c.equity.mean()),
                semi_share=semi_share,severe=int(h.realized_return.le(-.05).sum()),
                bull_fills=int(h.signal_regime.eq("BULL").sum()),bear_fills=int(h.signal_regime.eq("BEAR").sum()))

def run(root,prior_path):
    data=root/"data";results=root/"results";src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    raw=Path(prior_path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PRIOR_SHA:raise ValueError("prior hash")
    prior=json.loads(raw)
    if prior["schema"]!="kalman-bull-expected-return-v1" or prior["source_finality_certified"] or prior["new_holdout"]:raise ValueError("prior scope")
    ref={(r["cohort"],r["cap"],r["cost_bp"],r["asset"],r["mode"]):r for r in prior["scenarios"]}
    if len(ref)!=276:raise ValueError("prior count")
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
            q["symbol"]=s;q["signal_date"]=q.index;q["probability"]=q.prob;q["strategy"]="LOGISTIC";q["regime"]="BULL"
            oos.append(q)
    panel=pd.concat(panels,ignore_index=True);e=pd.concat(oos,ignore_index=True)
    if (folds,len(e),int(e.probability.ge(.6).sum()))!=(60,13120,1200):raise ValueError("coverage")
    old=pd.read_csv(results/"research/oos_trades.csv");old=old.loc[old.strategy.eq("LOGISTIC")]
    bear=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");bear=bear.loc[bear.candidate_family.eq("BEAR_LOGISTIC")]
    if len(old)!=439 or len(bear)!=89:raise ValueError("archive candidates")
    output=[];stress={};training=[];audit=0;maxerr=0.;parity=0
    for cohort,ex in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        p=panel.loc[~panel.symbol.isin(ex)].copy();ep=e.loc[~e.symbol.isin(ex)].copy().reset_index(drop=True)
        ep["ev"]=np.nan;ep["vol_scale"]=np.nan
        for y in (2024,2025,2026):
            tr,te=split_panel(p,y);pred=fit_predict(tr,te,train.COLUMNS)
            median=float(tr.loc[tr.natr14.gt(0),"natr14"].median())
            x=pd.concat([te[["symbol","signal_date"]],pred[["ev"]]],axis=1)
            x["vol_scale"]=[vol_scale(z,median) for z in te.natr14]
            m=ep.loc[ep.signal_date.dt.year.eq(y),["symbol","signal_date"]].merge(x,on=["symbol","signal_date"],validate="one_to_one",how="left")
            if len(m)!=len(te) or m[["ev","vol_scale"]].isna().any().any():raise ValueError("join")
            ep.loc[ep.signal_date.dt.year.eq(y),["ev","vol_scale"]]=m[["ev","vol_scale"]].to_numpy()
            training.append(dict(cohort=cohort,year=y,train_rows=len(tr),test_rows=len(te),median_natr=median,
                                 max_train_exit=str(tr.exit_date.max().date())))
        if not np.isfinite(ep[["ev","vol_scale"]]).all().all():raise ValueError("prediction coverage")
        orig=portfolio.prepared_events(old,prices,state,strategy="LOGISTIC",excluded=ex)
        be=portfolio.prepared_events(bear,prices,state,strategy="LOGISTIC",excluded=ex)
        def bull_events(f,vol=False,half=False):
            f=select_gap1(f,sessions)
            ev=portfolio.prepared_events(f,prices,state,strategy="LOGISTIC",excluded=set())
            lookup={(r.symbol,r.signal_date):r for r in f.itertuples()}
            return [{**r,"priority":float(lookup[(r["symbol"],r["signal_date"])].ev),
                     "scale":float(lookup[(r["symbol"],r["signal_date"])].vol_scale) if vol else (.5 if half else 1.)} for r in ev]
        ev=bull_events(ep.loc[cost_gate(ep.ev,20)])
        print("COHORT_INPUTS",cohort,len(ep),len(orig),len(ev),len(be),flush=True)
        for cap in (3,5):
            for cost in (20,40,80):
                v=bull_events(ep.loc[cost_gate(ep.ev,20)],vol=True)
                half=bull_events(ep.loc[cost_gate(ep.ev,20)],half=True)
                co=bull_events(ep.loc[cost_gate(ep.ev,cost)])
                cv=bull_events(ep.loc[cost_gate(ep.ev,cost)],vol=True)
                arms={"ORIGINAL":(orig+be,1.,None),"EV":(ev+be,1.,None),"HALF_ALL":(ev+be,.5,None),
                      "HALF_BULL":(half+be,1.,None),"VOL_BULL":(v+be,1.,None),"COST_BULL":(co+be,1.,None),
                      "COST_VOL_BULL":(cv+be,1.,None),"SEMI_CAP_BULL":(ev+be,1.,max(1,cap//2)),
                      "COST_VOL_SEMI_BULL":(cv+be,1.,max(1,cap//2))}
                curves={}
                for mode,(events,scale,semi_cap) in arms.items():
                    c,h,sk=simulate(events,marks,sessions,cap,cost,scale,semi_cap)
                    m=portfolio.performance(c);curves[mode]=c
                    output.append(dict(cohort=cohort,cap=cap,cost_bp=cost,mode=mode,candidates=len(events),fills=len(h),
                                       scale=scale,semi_cap=semi_cap,executable_research=True,skips=sk,**m,**row_metrics(c,h)))
                    if mode in ("ORIGINAL","EV"):
                        cc,hh,_=portfolio.simulate(events,prices,sessions,strategy=mode,cohort=cohort,max_positions=cap,
                                                   allocation=1/cap,round_trip_cost_bps=cost)
                        maxerr=max(maxerr,compare(c,h,cc,hh));audit+=1
                        oldmode="LOGISTIC_PLUS_BEAR" if mode=="ORIGINAL" else "ALL_EV_PLUS_BEAR"
                        r=ref[(cohort,cap,cost,"STOCKS",oldmode)]
                        if len(h)!=r["fills"] or any(abs(m[k]-r[k])>1e-10 for k in ("total_return","max_close_drawdown","average_gross_exposure")):
                            raise ValueError("prior metrics")
                        parity+=1
                target=float(curves["ORIGINAL"].gross_exposure.mean())
                c,h,sk,scale,err=exposure_match(ev+be,marks,sessions,cap,cost,target)
                curves["MATCH_EXPOSURE_DIAGNOSTIC"]=c
                output.append(dict(cohort=cohort,cap=cap,cost_bp=cost,mode="MATCH_EXPOSURE_DIAGNOSTIC",
                                   candidates=len(ev+be),fills=len(h),scale=scale,semi_cap=None,
                                   executable_research=False,matched_target=target,matched_error=err,
                                   skips=sk,**portfolio.performance(c),**row_metrics(c,h)))
                if (cohort,cap,cost)==("EXCLUDE_HIGH_RISK",5,20):
                    contrast=[("EV","ORIGINAL"),("HALF_ALL","ORIGINAL"),("HALF_BULL","ORIGINAL"),
                              ("VOL_BULL","EV"),("SEMI_CAP_BULL","EV"),("MATCH_EXPOSURE_DIAGNOSTIC","ORIGINAL")]
                    stress={a+" minus "+b:paired_boot(curves[a],curves[b]) for a,b in contrast}
        print("COHORT_DONE",cohort,len(output),flush=True)
    if (len(output),audit,parity,len(training),len(stress))!=(120,24,24,6,6):raise ValueError("scenario count")
    return dict(schema="kalman-bull-risk-budget-v1",research_only=True,approved_live=False,production_writes=False,
                new_holdout=False,source_finality_certified=False,source_sha=SOURCE,member_digests=[DATA_DIGEST,RESULT_DIGEST],
                prior_sha256=PRIOR_SHA,original_folds=folds,original_ledger_audit=audit,prior_parity=parity,
                original_max_error=maxerr,sessions=727,training=training,scenarios=output,stress=stress,
                limitations=["Previously inspected frozen history; source/PIT/listing HOLD.",
                             "Half-size controls fixed; HALF_ALL reduces Bear size too; all other executable alternatives preserve Bear entries and size except competition.",
                             "NATR sizing uses prior mature Bull training median, capped at full size; no leverage.",
                             "Cost gate subtracts incremental nominal roundtrip cost from 20bp EV label, before candidate nonoverlap; no retraining.",
                             "Semiconductor cap covers fixed four symbols, not comprehensive sectors; applies only at Bull entry.",
                             "Exact mean exposure matching is retrospective outcome-dependent and descriptive, never deployable; turnover and risk differ.",
                             "Block resampling descriptive; no future alpha or strategy promotion."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();r=run(Path(a.root),a.prior)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("BULL_RISK_BUDGET_OK",len(r["scenarios"]),r["prior_parity"],r["original_max_error"],flush=True)
