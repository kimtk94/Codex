"""Batch06 integrated retrospective research. No broker, live signal or production writes."""
import argparse, concurrent.futures, json, pathlib, sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_strategy"))
import strategy_batch as st
from strategy_batch import load,features,sha,dump,POLICY,SYMBOLS,HORIZONS,YEARS
MODELS=("logistic","ridge")
FAMILIES={"price_only":["r1","r5","r20","r60","gap20","gap200","vol20","z20","kalman"],"full":list(st.ALL_COLS)}
GATES=("prob55","net_positive","net_hurdle")
SIZING=("equal","inverse_vol","edge_vol")
SLOTS=(3,5)
RISK=("fixed80","regime80_35")
COSTS=(20,40,80)
POLICIES=[(g,s,k,r,c) for g in GATES for s in SIZING for k in SLOTS for r in RISK for c in COSTS]
CASH=100000.
CAP=.01
IMPACT=.5
EXPERIMENTS=[(h,m,y,f) for h in HORIZONS for m in MODELS for y in YEARS for f in FAMILIES]

def make_panel(b,h):
    """Construct features without dropping a test row for an unknown future outcome."""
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
        x["symbol"]=s;x["signal_date"]=x.index
        dv=(b[s].close*b[s].volume).where(b[s].volume>0)
        x["adv"]=dv.rolling(20,min_periods=20).median()
        rows.append(x.reset_index(drop=True))
    p=pd.concat(rows,ignore_index=True)
    for src in ("r20","r60","vol20","gap20"):p["rank_"+src]=p.groupby("signal_date")[src].rank(pct=True)
    p["breadth"]=p.r20.gt(0).where(p.r20.notna()).groupby(p.signal_date).transform("mean")
    p=p.replace([np.inf,-np.inf],np.nan)
    # Common feature support, including liquidity and risk inputs known at signal close.
    p=p.dropna(subset=st.ALL_COLS+["adv"]).sort_values(["signal_date","symbol"]).reset_index(drop=True)
    p=p[p.adv.gt(0)&p.vol20.gt(0)].copy()
    p["target"]=(p.gross>.002).astype(float).where(p.gross.notna()&p.exit_date.notna())
    assert not p.duplicated(["signal_date","symbol"]).any()
    return p

def forecasts(p,method,years,family):
    cols=FAMILIES[family];records=[];folds=[]
    for year in range(2017,2027):
        lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
        cal=pd.Timestamp(f"{year-1}-01-01");start=pd.Timestamp(f"{year-years}-01-01")
        tr=p[(p.signal_date>=start)&(p.signal_date<cal)&(p.exit_date<cal)&p.target.notna()]
        ca=p[(p.signal_date>=cal)&(p.signal_date<lo)&(p.exit_date<lo)&p.target.notna()]
        te=p[(p.signal_date>=lo)&(p.signal_date<hi)]
        if min(len(tr),len(ca),len(te))<100 or tr.target.nunique()!=2 or ca.target.nunique()!=2:raise ValueError("FOLD_SUPPORT_HOLD")
        assert tr.exit_date.max()<ca.signal_date.min() and ca.exit_date.max()<te.signal_date.min()
        scale=StandardScaler().fit(tr[cols])
        a,b,c=[scale.transform(z[cols]) for z in (tr,ca,te)]
        est=st.model(method).fit(a,tr.target.astype(int))
        rs=st.raw_score(est,b);ts=st.raw_score(est,c)
        calibrator=LogisticRegression(C=1.,max_iter=200,random_state=st.SEED).fit(rs.reshape(-1,1),ca.target.astype(int))
        prob=calibrator.predict_proba(ts.reshape(-1,1))[:,1]
        win=float(ca.loc[ca.target.eq(1),"gross"].mean())
        loss=float(ca.loc[ca.target.eq(0),"gross"].mean())
        mu=prob*win+(1-prob)*loss
        assert np.isfinite(prob).all() and np.isfinite(mu).all()
        z=te[["signal_date","symbol","adv","vol20","target"]].copy();z["p"]=prob;z["mu"]=mu;records.append(z)
        known=z.target.notna();prior=float(ca.target.mean())
        folds.append({"year":year,"train":len(tr),"calibration":len(ca),"inference":len(te),"evaluated":int(known.sum()),"train_last_exit":str(tr.exit_date.max().date()),"calibration_last_exit":str(ca.exit_date.max().date()),"test_first_signal":str(te.signal_date.min().date()),"brier":float(((z.loc[known,"p"]-z.loc[known,"target"])**2).mean()),"prior_brier":float(((prior-z.loc[known,"target"])**2).mean())})
    return pd.concat(records,ignore_index=True),folds

def matrix(q,key,dates):
    return q.pivot(index="signal_date",columns="symbol",values=key).reindex(index=dates,columns=SYMBOLS).to_numpy(float)

def gate_rank(prob,mu,vol,adv,eq,k,base,gate,sizing):
    # Estimated impact at signal close, using estimated order size and known trailing ADV.
    # A deliberately fixed hypothetical cost model, not a calibrated spread/impact model.
    available=np.isfinite(prob)&np.isfinite(mu)&np.isfinite(vol)&np.isfinite(adv)&(vol>0)&(adv>0)
    v=np.where(available,vol,.01);a=np.where(available,adv,1.)
    intent=np.minimum(eq[:,None]*.8/k[:,None],CAP*a)
    side=base[:,None]+np.minimum(.025,IMPACT*v*np.sqrt(intent/a))
    edge=mu-2*side
    eligible=available & np.where(gate[:,None]==0,prob>=.55,(prob>=.50)&(edge>np.where(gate[:,None]==1,0.,.003)))
    rank=np.where(gate[:,None]==0,prob,edge)
    weights=np.where(sizing[:,None]==0,1.,np.where(sizing[:,None]==1,1/np.maximum(v,.005),np.maximum(edge,0)/np.maximum(v,.005)))
    eligible &= np.isfinite(weights)&(weights>0)
    return eligible,np.where(eligible,rank,-np.inf),np.where(eligible,weights,0.)

def simulate(op,cl,prob,mu,vol,adv,stress,bench,h,policies=POLICIES):
    T,N=op.shape;P=len(policies)
    g=np.array([GATES.index(x[0]) for x in policies]);s=np.array([SIZING.index(x[1]) for x in policies])
    k=np.array([x[2] for x in policies]);risk=np.array([x[3]!="fixed80" for x in policies])
    base=np.array([x[4]/20000 for x in policies])
    cash=np.full(P,CASH);qty=np.zeros((P,N));due=np.full((P,N),-1,int);last=np.full((P,N),-2,int);rates=np.zeros((P,N))
    eq=np.zeros((T,P));daily=np.zeros((T,P));exposure=np.zeros((T,P));matched={x:np.zeros((T,P)) for x in bench}
    prev_eq=cash.copy();prev_exp=np.zeros(P);mincash=cash.copy();maxgross=np.zeros(P);maxheld=np.zeros(P,int)
    buys=np.zeros(P,int);sells=np.zeros(P,int);fee_paid=np.zeros(P);turnover=np.zeros(P);cap_limited=np.zeros(P,int)
    for t in range(T):
        held=qty>0
        if np.any(held&(~np.isfinite(op[t])|~np.isfinite(cl[t])|(op[t]<=0)|(cl[t]<=0))):raise ValueError("MISSING_HELD_MARK")
        o=np.nan_to_num(op[t],nan=0.);c=np.nan_to_num(cl[t],nan=0.)
        open_mark=(qty*o).sum(axis=1);open_eq=cash+open_mark
        if (open_eq<=0).any():raise ValueError("NONPOSITIVE_EQUITY")
        if t>0 and t+h-1<T:
            q=np.broadcast_to(prob[t-1],(P,N));m=np.broadcast_to(mu[t-1],(P,N))
            v=np.broadcast_to(vol[t-1],(P,N));a=np.broadcast_to(adv[t-1],(P,N))
            elig,rank,w=gate_rank(q,m,v,a,prev_eq,k,base,g,s)
            elig &= ~held & (last<t-1)
            rank=np.where(elig,rank,-np.inf)
            order=np.argsort(-rank,axis=1,kind="stable")
            ordered=np.take_along_axis(elig,order,axis=1)
            available_slots=k-held.sum(axis=1)
            take=ordered&(np.cumsum(ordered,axis=1)<=available_slots[:,None])
            sel=np.zeros_like(elig);np.put_along_axis(sel,order,take,axis=1)
            if np.any(sel&(o<=0)):raise ValueError("UNFILLABLE_SELECTED_OPEN")
            w=np.where(sel,w,0.);total=w.sum(axis=1)
            rel=np.divide(w,total[:,None],out=np.zeros_like(w),where=total[:,None]>0)
            target=np.where(risk&stress[t-1],.35,.8)
            # Risk target limits new buying only. Existing marked positions are not liquidated.
            budget=np.minimum(prev_eq*target*sel.sum(axis=1)/k,np.maximum(0,open_eq*target-open_mark))
            desire=np.minimum(rel*budget[:,None],prev_eq[:,None]*np.minimum(.4,1.2/k)[:,None])
            ad=np.where(np.isfinite(a)&(a>0),a,1.)
            vv=np.where(np.isfinite(v)&(v>0),v,.01)
            cap_limited+=(sel&(desire>CAP*ad)).sum(axis=1)
            desire=np.minimum(desire,CAP*ad)
            est=base[:,None]+np.minimum(.025,IMPACT*vv*np.sqrt(desire/ad))
            need=(desire*(1+est)).sum(axis=1)
            scale=np.clip(np.divide(np.maximum(cash,0),need,out=np.ones(P),where=need>0),0,1)
            notional=desire*scale[:,None]
            buy=np.divide(notional,o,out=np.zeros_like(notional),where=o>0)
            new=buy>1e-12;buy=np.where(new,buy,0.);notional=np.where(new,notional,0.)
            fee_rate=base[:,None]+np.minimum(.025,IMPACT*vv*np.sqrt(notional/ad))
            entryfee=(notional*fee_rate).sum(axis=1)
            qty+=buy;due[new]=t+h-1;rates[new]=fee_rate[new]
            cash-=notional.sum(axis=1)+entryfee;fee_paid+=entryfee
            buys+=new.sum(axis=1);turnover+=notional.sum(axis=1)/open_eq
        mincash=np.minimum(mincash,cash)
        mark=(qty*o).sum(axis=1);after=cash+mark
        exp=mark/after;exposure[t]=exp
        maxgross=np.maximum(maxgross,exp);maxheld=np.maximum(maxheld,(qty>0).sum(axis=1))
        if np.any(cash< -1e-7) or np.any(maxheld>k) or np.any(exp>1+1e-9):raise ValueError("LEDGER_CONSTRAINT")
        for name,(bo,bc) in bench.items():
            overnight=bo[t]/bc[t-1]-1 if t else 0.
            intraday=bc[t]/bo[t]-1
            matched[name][t]=(1+prev_exp*overnight)*(1+exp*intraday)-1
        sell=(due==t)&(qty>0)
        if np.any(sell&(c<=0)):raise ValueError("INVALID_EXIT")
        proceeds=np.where(sell,qty*c,0.);exitfee=(proceeds*rates).sum(axis=1)
        before=cash+(qty*c).sum(axis=1)
        turnover+=proceeds.sum(axis=1)/before
        cash+=proceeds.sum(axis=1)-exitfee;fee_paid+=exitfee
        sells+=sell.sum(axis=1);qty[sell]=0;due[sell]=-1;last[sell]=t;rates[sell]=0
        close_mark=(qty*c).sum(axis=1);val=cash+close_mark
        if np.any(val<=0):raise ValueError("NONPOSITIVE_CLOSE")
        eq[t]=val;daily[t]=val/prev_eq-1
        prev_eq=val;prev_exp=close_mark/val
    if np.any(qty>0) or not np.array_equal(buys,sells):raise ValueError("UNSETTLED_LEDGER")
    return {"equity":eq,"daily":daily,"exposure":exposure,"matched":matched,"trades":buys,"min_cash":mincash,"max_gross":maxgross,"max_held":maxheld,"fees":fee_paid,"turnover":turnover,"capacity_limited":cap_limited}

def report(res,dates,h,model,years,family,folds):
    eq=res["equity"];ret=res["daily"];exp=res["exposure"];matched=res["matched"]
    base=np.vstack([np.full((1,len(POLICIES)),CASH),eq])
    dd=(base/np.maximum.accumulate(base,axis=0)-1).min(axis=0)
    total=eq[-1]/CASH-1
    sd=ret.std(axis=0,ddof=1)
    sharpe=np.divide(ret.mean(axis=0)*np.sqrt(252),sd,out=np.zeros_like(sd),where=sd>0)
    bench={x:np.prod(1+v,axis=0)-1 for x,v in matched.items()}
    # Vectorize aggregation over all policies at each calendar boundary.
    yrs=dates.year;months=dates.to_period("M")
    ay={y:np.prod(1+ret[yrs==y],axis=0)-1 for y in sorted(set(yrs))}
    am={m:np.prod(1+ret[months==m],axis=0)-1 for m in months.unique()}
    bm={x:{m:np.prod(1+v[months==m],axis=0)-1 for m in months.unique()} for x,v in matched.items()}
    summary=[];annual=[];monthly=[]
    group=f"h{h}_{model}_{years}y_{family}"
    for j,(g,s,k,r,c) in enumerate(POLICIES):
        ident=f"{group}__{g}__{s}__k{k}__{r}__c{c}"
        summary.append({"id":ident,"group":group,"horizon":h,"model":model,"train_years":years,"family":family,"gate":g,"sizing":s,"slots":k,"risk":r,"cost_bp":c,"sessions":len(dates),"return":float(total[j]),"cagr":float((1+total[j])**(252/len(dates))-1),"daily_close_mdd":float(dd[j]),"sharpe_zero_rf":float(sharpe[j]),"avg_open_exposure":float(exp[:,j].mean()),"max_open_exposure":float(res["max_gross"][j]),"max_positions_observed":int(res["max_held"][j]),"min_cash":float(res["min_cash"][j]),"roundtrips":int(res["trades"][j]),"fees":float(res["fees"][j]),"turnover_sum":float(res["turnover"][j]),"capacity_limited":int(res["capacity_limited"][j]),"matched_spy_return":float(bench["SPY"][j]),"matched_qqq_return":float(bench["QQQ"][j]),"scientific_status":"HOLD"})
        for y,v in ay.items():annual.append({"id":ident,"year":int(y),"return":float(v[j])})
        for m,v in am.items():monthly.append({"id":ident,"month":str(m),"return":float(v[j]),"matched_spy":float(bm["SPY"][m][j]),"matched_qqq":float(bm["QQQ"][m][j])})
    return group,summary,annual,monthly,[{"group":group,**f} for f in folds]

def run_h(data,out,h,smoke=False):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    p=make_panel(b,h)
    dates=b["SPY"].index;dates=dates[(dates>=pd.Timestamp("2017-01-01"))&(dates<=pd.Timestamp(POLICY["end"]))]
    op=np.stack([b[s].adj_open.reindex(dates).to_numpy(float) for s in SYMBOLS],axis=1)
    cl=np.stack([b[s].adj_close.reindex(dates).to_numpy(float) for s in SYMBOLS],axis=1)
    sp=b["SPY"].adj_close;vx=b["^VIX"].adj_close
    stress=((sp.shift(1)<sp.rolling(200,min_periods=200).mean().shift(1))|(vx.shift(1)>=25)).reindex(dates).to_numpy(bool)
    bench={s:(b[s].adj_open.reindex(dates).to_numpy(float),b[s].adj_close.reindex(dates).to_numpy(float)) for s in ("SPY","QQQ")}
    summaries=[];annual=[];monthly=[];folds=[]
    ex=[(m,y,f) for hh,m,y,f in EXPERIMENTS if hh==h]
    if smoke:ex=[("logistic",3,"price_only")]
    for model,years,family in ex:
        q,fs=forecasts(p,model,years,family)
        arr=[matrix(q,k,dates) for k in ("p","mu","vol20","adv")]
        res=simulate(op,cl,*arr,stress,bench,h)
        key,a,b1,c,d=report(res,dates,h,model,years,family,fs)
        summaries+=a;annual+=b1;monthly+=c;folds+=d
        print("INTEGRATED",key,len(a),len(q),flush=True)
    dest=out/f"h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,r in [("summary",summaries),("annual",annual),("monthly",monthly),("folds",folds)]:pd.DataFrame(r).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    return h

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    if smoke:hs=[run_h(data,out,4,True)]
    else:
        hs=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_h,data,out,h) for h in HORIZONS]):hs.append(f.result())
    counts={}
    for name in ("summary","annual","monthly","folds"):
        a=pd.concat([pd.read_csv(out/f"h{h}"/(name+".csv")) for h in sorted(hs)],ignore_index=True)
        a.to_csv(out/(name+".csv"),index=False,float_format="%.12g");counts[name]=len(a)
    assert counts["summary"]==(108 if smoke else 3456)
    dump(out/"integrated_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","counts":counts,"input_manifest_sha256":sha(data/"data_manifest.json"),"source_identity_excluded":["IONQ"],"raw_predictions_published":False,"gate":"fixed predeclared hypotheses; no posthoc champion promotion","price_basis":"retrospective adjusted vendor OHLC; hypothetical fills and costs","risk":"new-buy targets only; no forced liquidation; no borrowing"})
    print("INTEGRATED_COMPLETE",counts,flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args()
    run(a.data,a.out,a.workers,a.smoke)
