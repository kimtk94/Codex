"""Research-only capital allocation replay. No production access or writes."""
import argparse, concurrent.futures, json, pathlib, sys
import numpy as np
import pandas as pd
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import load, features, pred, dump, sha, HORIZONS, RULES, CORE, POLICY

METHODS=("equal","signal","inverse_vol","kelly_approx","candidate_risk_parity","candidate_mean_variance","downside_budget")
LIMITS=(3,5,10)
COSTS=(20,40,80)
POLICIES=[(m,k,c) for m in METHODS for k in LIMITS for c in COSTS]
SYMBOLS=[s for s in CORE if s!="IONQ"]
N=len(SYMBOLS)
BASE_CASH=100000.
ABSOLUTE={"kelly_approx","downside_budget"}
EXPERIMENTS=[(h,r,0) for h in HORIZONS for r in RULES]+[(h,"logistic",y) for h in HORIZONS for y in (3,5,7)]
EVAL_START="2017-01-01"
END=POLICY["end"]

def project_simplex(v):
    u=np.sort(v)[::-1]; css=np.cumsum(u)-1
    rho=np.flatnonzero(u-css/np.arange(1,len(u)+1)>0)[-1]
    return np.maximum(v-css[rho]/(rho+1),0)

def candidate_alloc(cov,mean):
    n=len(mean)
    if n==1:return np.ones(1),np.ones(1),0.
    diag=np.maximum(np.diag(cov),1e-10)
    c=.8*cov+.2*np.diag(diag)+np.eye(n)*1e-10
    c=c/np.median(diag)
    x=1/np.sqrt(np.diag(c)*n)
    for _ in range(12):
        for j in range(n):
            a=c[j,j]; b=c[j]@x-a*x[j]; d=np.sqrt(b*b+4*a)
            x[j]=2/(b+d) if b>=0 else (d-b)/(2*a)
    rp=x/x.sum()
    contrib=rp*(c@rp); contrib=contrib/contrib.sum()
    err=float(np.max(np.abs(contrib-1/n)))
    # Long-only candidate-basket optimizer; historical daily mean shrinkage to zero.
    cv=.8*cov+.2*np.diag(diag)+np.eye(n)*1e-10
    mu=.25*mean
    step=1/(5*max(float(np.linalg.eigvalsh(cv)[-1]),1e-10))
    mv=np.full(n,1/n)
    for _ in range(24):mv=project_simplex(mv+step*(mu-5*(cv@mv)))
    return rp,mv,err

def prep(b,h,rule,years):
    dates=b["SPY"].index
    dates=dates[(dates>=pd.Timestamp(EVAL_START))&(dates<=pd.Timestamp(END))]
    opens=np.stack([b[s].adj_open.reindex(dates).to_numpy(float) for s in SYMBOLS],axis=1)
    closes=np.stack([b[s].adj_close.reindex(dates).to_numpy(float) for s in SYMBOLS],axis=1)
    returns=pd.DataFrame({s:b[s].adj_close.pct_change(fill_method=None) for s in SYMBOLS})
    cand=np.zeros((len(dates),N),bool);score=np.zeros((len(dates),N))
    vol=np.full((len(dates),N),np.nan);kelly=np.zeros((len(dates),N))
    for j,s in enumerate(SYMBOLS):
        f=features(b[s],b["SPY"],b["^VIX"],h)
        p=pred(f,rule,years)
        if p.empty:continue
        p=p.loc[p.index.intersection(dates)]
        ii=dates.get_indexer(p.index)
        cand[ii,j]=p.candidate.to_numpy(bool);score[ii,j]=p.score.to_numpy(float);vol[ii,j]=p.vol20.to_numpy(float)
        # Outcome is known only at exit close; same-close signal can use that past outcome.
        outcomes=p.loc[p.candidate,["exit_date","net"]].set_index("exit_date").net
        assert not outcomes.index.duplicated().any()
        matured=outcomes.reindex(dates)
        mu=matured.rolling(252,min_periods=30).mean()
        var=matured.rolling(252,min_periods=30).var(ddof=1)
        kelly[:,j]=(.25*mu/var.clip(lower=1e-6)).clip(0,.15).fillna(0).to_numpy()
    W=np.zeros((len(dates),len(METHODS),N));orders=np.zeros((len(dates),N),int)
    rp_err=[];risk_days=0
    for i,date in enumerate(dates):
        # Fixed order shared by every sizing scheme; ties use canonical symbol order.
        order=np.argsort(-score[i],kind="stable");orders[i]=order
        ids=order[cand[i,order]]
        if len(ids)==0:continue
        W[i,0,ids]=1
        W[i,1,ids]=np.linspace(2,1,len(ids)) if len(ids)>1 else 1
        # Equal scores receive equal signal weight, rather than arbitrary order.
        for v in np.unique(score[i,ids]):
            same=ids[score[i,ids]==v]; W[i,1,same]=np.mean(W[i,1,same])
        W[i,2,ids]=1/np.maximum(vol[i,ids],.005)
        W[i,3,ids]=kelly[i,ids]
        W[i,6,ids]=.01/np.maximum(.01,2*vol[i,ids]*np.sqrt(h))
        pos=returns.index.get_loc(date)
        window=returns.iloc[max(0,pos-59):pos+1,ids].to_numpy(float)
        if len(window)<60 or not np.isfinite(window).all():
            continue # explicit zero allocation for risk covariance-dependent methods
        cov=np.cov(window,rowvar=False,ddof=1)
        cov=np.atleast_2d(cov)
        rp,mv,err=candidate_alloc(cov,window.mean(axis=0))
        W[i,4,ids]=rp;W[i,5,ids]=mv;rp_err.append(err);risk_days+=1
    if not np.isfinite(W).all():raise ValueError("INVALID_WEIGHTS")
    bench={s:(b[s].adj_open.reindex(dates).to_numpy(float),b[s].adj_close.reindex(dates).to_numpy(float)) for s in ("SPY","QQQ")}
    return dates,opens,closes,cand,W,orders,bench,{"risk_days":risk_days,"risk_parity_max_contribution_error":max(rp_err,default=0.)}

def simulate(opens,closes,cand,W,orders,h,bench,policies=POLICIES):
    T,N=opens.shape;P=len(policies)
    mid=np.array([METHODS.index(m) for m,_,_ in policies]);ks=np.array([k for _,k,_ in policies])
    fee=np.array([c/20000 for _,_,c in policies]);absolute=np.array([m in ABSOLUTE for m,_,_ in policies])
    cap=np.minimum(.40,1.5/ks)
    cash=np.full(P,BASE_CASH);qty=np.zeros((P,N));due=np.full((P,N),-1,int);last_exit=np.full((P,N),-2,int)
    equity=np.empty((T,P));daily=np.empty((T,P));exposure=np.empty((T,P));matched={s:np.empty((T,P)) for s in bench}
    turnover=np.zeros(P);fills=np.zeros(P,int);exits=np.zeros(P,int);min_cash=cash.copy();max_gross=np.zeros(P);max_open=np.zeros(P,int)
    prev_eq=cash.copy();prev_exp=np.zeros(P)
    for t in range(T):
        o=opens[t];c=closes[t]
        held=qty>0
        if np.any(held&(~np.isfinite(o)|~np.isfinite(c))):raise ValueError("MISSING_HELD_MARK")
        op=np.nan_to_num(o,nan=0.);cl=np.nan_to_num(c,nan=0.)
        eq_open=cash+(qty*op).sum(axis=1)
        if np.any(eq_open<=0):raise ValueError("NONPOSITIVE_EQUITY")
        # Signals at prior close only; current-open price is used solely for affordability.
        # Fixed end-of-study cutoff is known in advance; no unresolved terminal holdings.
        if t>0 and t+h-1<T:
            w=W[t-1,mid,:]
            elig=cand[t-1] & ~held & (last_exit<t-1) & (w>0) & (op>0)
            slots=ks-held.sum(axis=1)
            order=orders[t-1]
            ordered=elig[:,order]
            take=ordered&(np.cumsum(ordered,axis=1)<=slots[:,None])
            sel=np.zeros_like(elig);sel[:,order]=take
            w=np.where(sel,w,0.);total=w.sum(axis=1)
            rel=np.divide(w,total[:,None],out=np.zeros_like(w),where=total[:,None]>0)
            weights=np.where(absolute[:,None],w,rel*(sel.sum(axis=1)/ks)[:,None])
            weights=np.minimum(weights,cap[:,None])
            desired=eq_open[:,None]*weights
            expense=desired.sum(axis=1)*(1+fee)
            scale=np.clip(np.divide(np.maximum(cash,0),expense,out=np.ones(P),where=expense>0),0,1)
            notional=desired*scale[:,None]
            buy=np.divide(notional,op,out=np.zeros_like(notional),where=op>0)
            new=buy>1e-12
            buy=np.where(new,buy,0.);notional=np.where(new,notional,0.)
            qty+=buy;due[new]=t+h-1
            cash-=notional.sum(axis=1)*(1+fee)
            fills+=new.sum(axis=1);turnover+=notional.sum(axis=1)/eq_open
        min_cash=np.minimum(min_cash,cash)
        if np.any(cash < -1e-7):raise AssertionError("NEGATIVE_CASH")
        mark=(qty*op).sum(axis=1);eq_open_after=cash+mark
        exp_open=mark/eq_open_after
        max_gross=np.maximum(max_gross,exp_open);max_open=np.maximum(max_open,(qty>0).sum(axis=1))
        if np.any(max_open>ks) or np.any(exp_open>1+1e-9):raise AssertionError("LIMIT_BREACH")
        # Exposure-matched frictionless benchmark, splits overnight and intraday exposure.
        for s,(bo,bc) in bench.items():
            overnight=bo[t]/bc[t-1]-1 if t else 0.
            intraday=bc[t]/bo[t]-1
            matched[s][t]=(1+prev_exp*overnight)*(1+exp_open*intraday)-1
        sell=(due==t)&(qty>0)
        if np.any(sell&(cl<=0)):raise ValueError("INVALID_EXIT")
        proceeds=np.where(sell,qty*cl,0.)
        eq_close_before=cash+(qty*cl).sum(axis=1)
        turnover+=proceeds.sum(axis=1)/eq_close_before
        cash+=proceeds.sum(axis=1)*(1-fee)
        exits+=sell.sum(axis=1);qty[sell]=0;due[sell]=-1;last_exit[sell]=t
        close_hold=(qty*cl).sum(axis=1)
        eq=cash+close_hold
        if np.any(eq<=0):raise ValueError("NONPOSITIVE_CLOSE_EQUITY")
        equity[t]=eq;daily[t]=eq/prev_eq-1
        exposure[t]=exp_open
        prev_eq=eq;prev_exp=close_hold/eq
    if np.any(qty>0) or not np.array_equal(fills,exits):raise AssertionError("UNSETTLED_LEDGER")
    if not np.isfinite(equity).all() or np.any(min_cash < -1e-7):raise AssertionError("INVALID_LEDGER")
    return equity,daily,exposure,matched,turnover,fills,min_cash,max_gross,max_open

def metrics(eq,ret,initial):
    path=np.vstack([np.full((1,eq.shape[1]),initial),eq])
    dd=(path/np.maximum.accumulate(path,axis=0)-1).min(axis=0)
    sd=ret.std(axis=0,ddof=1)
    sharpe=np.divide(ret.mean(axis=0)*np.sqrt(252),sd,out=np.zeros(eq.shape[1]),where=sd>0)
    total=eq[-1]/initial-1
    return total,(1+total)**(252/len(eq))-1,dd,sharpe,sd*np.sqrt(252)

def run_one(data,out,experiment):
    h,rule,y=experiment; b,m=load(data)
    dates,op,cl,cand,W,order,bench,diag=prep(b,h,rule,y)
    eq,ret,exp,matched,turnover,fills,min_cash,max_gross,max_open=simulate(op,cl,cand,W,order,h,bench)
    total,cagr,dd,sharpe,vol=metrics(eq,ret,BASE_CASH)
    mret={s:np.prod(1+x,axis=0)-1 for s,x in matched.items()}
    full={s:float(bc[-1]/bo[0]-1) for s,(bo,bc) in bench.items()}
    summary=[];annual=[];monthly=[]
    months=dates.to_period("M");year=dates.year
    for j,(method,k,c) in enumerate(POLICIES):
        ident=f"{rule}_h{h}_train{y}__{method}__p{k}__c{c}"
        summary.append({"id":ident,"model":rule,"horizon":h,"train_years":y,"method":method,"max_positions":k,"cost_bp":c,"n_symbols":N,"sessions":len(dates),"return":float(total[j]),"cagr":float(cagr[j]),"daily_close_mdd":float(dd[j]),"sharpe_zero_rf":float(sharpe[j]),"annual_volatility":float(vol[j]),"avg_open_exposure":float(exp[:,j].mean()),"max_open_exposure":float(max_gross[j]),"max_positions_observed":int(max_open[j]),"min_cash":float(min_cash[j]),"roundtrips":int(fills[j]),"turnover_sum":float(turnover[j]),"matched_spy_return":float(mret["SPY"][j]),"matched_qqq_return":float(mret["QQQ"][j]),"buyhold_spy_return":full["SPY"],"buyhold_qqq_return":full["QQQ"],"excess_matched_spy":float(total[j]-mret["SPY"][j]),"risk_days":diag["risk_days"],"risk_parity_max_contribution_error":diag["risk_parity_max_contribution_error"],"scientific_status":"HOLD"})
        for yy in sorted(set(year)):
            a=year==yy; prev=eq[np.flatnonzero(a)[0]-1,j] if np.flatnonzero(a)[0]>0 else BASE_CASH
            path=np.r_[prev,eq[a,j]]; mdd=float((path/np.maximum.accumulate(path)-1).min())
            annual.append({"id":ident,"year":int(yy),"return":float(np.prod(1+ret[a,j])-1),"close_mdd":mdd,"exposure":float(exp[a,j].mean()),"matched_spy":float(np.prod(1+matched["SPY"][a,j])-1)})
        for mm in months.unique():
            a=months==mm
            monthly.append({"id":ident,"month":str(mm),"return":float(np.prod(1+ret[a,j])-1),"matched_spy":float(np.prod(1+matched["SPY"][a,j])-1),"matched_qqq":float(np.prod(1+matched["QQQ"][a,j])-1)})
    key=f"{rule}_h{h}_train{y}";dest=out/key;dest.mkdir(parents=True,exist_ok=True)
    for name,rows in [("summary",summary),("annual",annual),("monthly",monthly)]:pd.DataFrame(rows).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    print("CAPITAL",key,len(summary),flush=True)
    return key

def run(data,out,workers,only=None,reference=None):
    out.mkdir(parents=True,exist_ok=True)
    b,m=load(data)
    if m["ready"]!=26 or set(CORE)-set(b):raise ValueError("DATA_COVERAGE_HOLD")
    for r in m["symbols"]:
        if r["symbol"] in SYMBOLS and (r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) or r["status"]!="RESEARCH_GRADE"):raise ValueError("CORE_GAP_HOLD:"+r["symbol"])
    comparison={"state":"NO_REFERENCE_HOLD"}
    if reference:
        orig=json.loads(reference.read_text(encoding="utf-8-sig"))
        x={a["symbol"]:a.get("sha256") for a in orig["symbols"]};z={a["symbol"]:a.get("sha256") for a in m["symbols"]}
        same=sorted(s for s in z if z[s] and z[s]==x.get(s))
        comparison={"state":"EXACT_SYMBOL_FILES" if len(same)==26 else "NEW_VENDOR_SNAPSHOT_HOLD","identical_files":len(same),"different_symbols":sorted(set(z)-set(same)),"reference_manifest_sha256":sha(reference)}
    exps=[e for e in EXPERIMENTS if only is None or e==(4,"logistic",7)]
    if only:
        keys=[run_one(data,out,e) for e in exps]
    else:
        keys=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            f={pool.submit(run_one,data,out,e):e for e in exps}
            for future in concurrent.futures.as_completed(f):keys.append(future.result())
    for name in ("summary","annual","monthly"):
        rows=pd.concat([pd.read_csv(out/k/(name+".csv")) for k in sorted(keys)],ignore_index=True)
        rows.to_csv(out/(name+".csv"),index=False,float_format="%.12g")
    result=pd.read_csv(out/"summary.csv")
    assert len(result)==len(exps)*63 and not result.id.duplicated().any()
    dump(out/"receipt.json",{**POLICY,"status":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","experiment_groups":len(exps),"portfolio_cases":len(result),"expected_full_cases":2016,"data_manifest_sha256":sha(data/"data_manifest.json"),"snapshot_comparison":comparison,"excluded_unverified_identity":["IONQ"],"source_policy":"vendor retrospectively adjusted prices, fixed selected universe, no independent close certification","cash_constraints":"long only, no borrowed cash, exits at close cannot fund same-day opens","raw_data_published":False})
    print("CAPITAL_COMPLETE",len(result),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--reference",type=pathlib.Path);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args()
    run(a.data,a.out,a.workers,True if a.smoke else None,a.reference)
