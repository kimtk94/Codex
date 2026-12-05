"""Rehearse the inactive protocol on exact previously inspected historical inputs."""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd
from evaluator import *
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kalman_bull_risk_budget"))
from risk_budget import (SOURCE,DATA_DIGEST,RESULT_DIGEST,CORE,EXCLUDE,verify,bull_gate,split_panel,
                         fit_predict,select_gap1,vol_scale,simulate as old_simulate)
PRIOR_SHA="4ad3be00ea60054e63756f394b40789d0c69762513e644f0527769d3b165426f"
PROPOSAL=Path(__file__).resolve().parents[1]/"kalman_validation_preflight"/"PROPOSAL.json"

def run(root,prior_path):
    prop=json.loads(PROPOSAL.read_text(encoding="utf-8"))
    sys.path.insert(0,str(PROPOSAL.parent));from preflight import validate_proposal
    validate_proposal(prop)
    if tuple(prop["symbols"])!=UNIVERSE or prop["execution_cost_bp"]!=list(COSTS):
        raise ValueError("proposal scope")
    data=root/"data";results=root/"results";src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    b=Path(prior_path).read_bytes()
    if hashlib.sha256(b).hexdigest()!=PRIOR_SHA:raise ValueError("prior")
    hist=json.loads(b)
    if hist["schema"]!="kalman-frozen-strategy-attribution-v1" or hist["new_holdout"] or hist["approved_live"]:raise ValueError("prior scope")
    ref={(r["mode"],r["arm"],r["cost_bp"]):r for r in hist["scenarios"] if r["cohort"]=="EXCLUDE_HIGH_RISK" and r["cap"]==5}
    sys.path.insert(0,str(src/"research/kalman_daily20"));import train,portfolio
    market=data/"market";features=data/"features";ctx=train.context_frame(market)
    prices={s:train.load_bars(train.market_file(market,s))[["open","close"]] for s in CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    nr=0
    for s,px in prices.items():
        if s=="^VIX":continue
        f=pd.read_csv(results/"research/factor_lineage"/(s.lower()+".csv.gz"))
        if not np.array_equal(px.index.strftime("%Y-%m-%d"),f.session) or not np.allclose(px.close,f.daily20_adjusted_close,rtol=0,atol=1e-7):raise ValueError("lineage")
        nr+=len(px)
    cal=portfolio.validate_sessions(prices);state=portfolio.market_state(prices)
    if (len(prices),nr,len(cal),str(cal[-1].date()))!=(26,59150,727,"2026-11-23"):raise ValueError("coverage")
    marks=price_panel(prices,cal)
    panels=[];oos=[];folds=0
    for s in UNIVERSE:
        f=train.feature_frame(s,market,features,ctx,20.)
        x=f.copy();x["symbol"]=s;x["signal_date"]=x.index;panels.append(x)
        for y in (2024,2025,2026):
            model,test,_=train.model_year(f,y)
            if model is None:raise ValueError("abstention")
            folds+=1;q=test.loc[bull_gate(test)].copy()
            q["symbol"]=s;q["signal_date"]=q.index;q["probability"]=q.prob;q["strategy"]="LOGISTIC";q["regime"]="BULL";oos.append(q)
    panel=pd.concat(panels,ignore_index=True);ep=pd.concat(oos,ignore_index=True)
    if (folds,len(ep))!=(48,10496):raise ValueError("model coverage")
    ep["ev"]=np.nan;ep["vol_scale"]=np.nan;training=[]
    for y in (2024,2025,2026):
        tr,te=split_panel(panel,y);pred=fit_predict(tr,te,train.COLUMNS)
        med=float(tr.loc[tr.natr14.gt(0),"natr14"].median())
        x=pd.concat([te[["symbol","signal_date"]],pred[["ev"]]],axis=1)
        x["vol_scale"]=[vol_scale(v,med) for v in te.natr14]
        m=ep.loc[ep.signal_date.dt.year.eq(y),["symbol","signal_date"]].merge(x,on=["symbol","signal_date"],validate="one_to_one",how="left")
        if len(m)!=len(te) or m[["ev","vol_scale"]].isna().any().any():raise ValueError("join")
        ep.loc[ep.signal_date.dt.year.eq(y),["ev","vol_scale"]]=m[["ev","vol_scale"]].to_numpy()
        training.append({"year":y,"train_rows":len(tr),"test_rows":len(te),"max_train_exit":str(tr.exit_date.max().date())})
    old=pd.read_csv(results/"research/oos_trades.csv");old=old.loc[old.strategy.eq("LOGISTIC")]
    bear=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");bear=bear.loc[bear.candidate_family.eq("BEAR_LOGISTIC")]
    orig=portfolio.prepared_events(old,prices,state,strategy="LOGISTIC",excluded=EXCLUDE)
    be=portfolio.prepared_events(bear,prices,state,strategy="LOGISTIC",excluded=EXCLUDE)
    def bull(threshold,half):
        f=select_gap1(ep.loc[ep.ev.gt(threshold)],cal)
        events=portfolio.prepared_events(f,prices,state,strategy="LOGISTIC",excluded=set())
        lookup={(r.symbol,r.signal_date):r for r in f.itertuples()}
        return [{**r,"priority":float(lookup[(r["symbol"],r["signal_date"])].ev),
                   "scale":.5 if half else float(lookup[(r["symbol"],r["signal_date"])].vol_scale)} for r in events]
    arms={"ORIGINAL":orig+be,"HALF_BULL":bull(0.,True)+be,"COST_VOL_BULL_FIXED60":bull(.006,False)+be}
    rows=[];checks=0;prior_checks=0;maxerr=0.;maxprior=0.;streams={}
    for mode,events in arms.items():
        tickets=compile_tickets(events,cal);digest=stream_digest(tickets,cal);streams[mode]={"candidates":len(tickets),"sha256":digest}
        for cost in COSTS:
            for asset in ASSETS:
                c,h,sk=evaluate(tickets,cal,marks,mode,cost,asset)
                pm=marks if asset=="STOCKS" else {**marks,**{s:marks[asset] for s in UNIVERSE}}
                z,zh,zsk=old_simulate(events,pm,cal,CAP,cost)
                def keys(h):return set(map(tuple,h[list(KEY)].itertuples(index=False,name=None)))
                err=float(np.max(np.abs(c.equity-z.equity)))
                if len(h):
                    j=h.merge(zh,on=list(KEY),validate="one_to_one")
                    err=max(err,float(np.max(np.abs(j.net_pnl_x-j.net_pnl_y))))
                if err>1e-6 or keys(h)!=keys(zh) or not c.active_positions.eq(z.active_positions).all() or any(v!=zsk[k] for k,v in sk.items()):
                    raise ValueError("independent ledger parity")
                checks+=1;maxerr=max(maxerr,err)
                m=metrics(c,h)
                oldmode="COST_VOL_BULL" if mode=="COST_VOL_BULL_FIXED60" else mode
                if mode!="COST_VOL_BULL_FIXED60" or cost==80:
                    r=ref[(oldmode,asset,cost)]
                    err=max(abs(m[k]-r[k]) for k in ("total_return","max_close_drawdown","average_gross_exposure"))
                    if err>1e-10 or m["fills"]!=r["fills"]:raise ValueError("prior archive parity")
                    maxprior=max(maxprior,err);prior_checks+=1
                rows.append(dict(mode=mode,cost_bp=cost,asset=asset,candidate_sha256=digest,**m))
        print("MODE_DONE",mode,len(tickets),digest,flush=True)
    if (len(rows),checks,prior_checks)!=(36,36,28):raise ValueError("scenario scope")
    return dict(schema="kalman-offline-independent-evaluator-v1",research_only=True,approved_live=False,
                capture_authorized=False,production_writes=False,new_holdout=False,source_finality_certified=False,
                new_study_admitted_sessions=0,source_sha=SOURCE,prior_sha256=PRIOR_SHA,
                sessions=len(cal),model_folds=folds,training=training,streams=streams,
                ledger_checks=checks,ledger_max_abs_error=maxerr,prior_checks=prior_checks,
                prior_max_abs_error=maxprior,scenarios=rows,
                limitations=["Already inspected adjusted historical data, no prospective observations or certification.",
                "Secondary fixed60 admission is invariant across costs; 20/40bp rows differ from prior cost-varying admission.",
                "Independent cash implementation; signal generator shared with prior frozen code. No certification, live capture or signal approval."])
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();r=run(Path(a.root),a.prior)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("OFFLINE_EVALUATOR_OK",r["ledger_checks"],r["prior_checks"],r["ledger_max_abs_error"],r["prior_max_abs_error"],flush=True)
