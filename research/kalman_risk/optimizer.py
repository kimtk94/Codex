"""Retrospective sleeve risk allocation; no security orders or actual fills."""
import argparse,json,pathlib,sys
import numpy as np
import pandas as pd
from scipy.optimize import minimize,linprog
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_dynamic"))
import allocation as al
from allocation import load,choose,rebalance,record,sha,dump,POLICY,SOURCES,MONTHS,BENCH,COHORTS,COSTS,OVERLAY,START,BASE
METHODS=("equal","inverse_vol","min_variance","min_cvar")
LOOK=(24,36)
GUARDS=("none","dd15_half")
CONFIG=[(l,m,g) for l in LOOK for m in METHODS for g in GUARDS]
K=20
CAP=.20
TAIL=.10
def capped_proportional(v,cap=CAP):
    v=np.asarray(v,float);w=np.zeros_like(v);active=np.ones(len(v),bool)
    if len(v)*cap<1-1e-12 or not np.isfinite(v).all() or (v<=0).any():raise ValueError("WEIGHT_SUPPORT")
    while active.any():
        x=(1-w.sum())*v[active]/v[active].sum()
        ix=np.flatnonzero(active)
        hit=x>cap
        if not hit.any():w[ix]=x;break
        w[ix[hit]]=cap;active[ix[hit]]=False
    return w
def validate_weights(w):
    if not np.isfinite(w).all() or np.any(w< -1e-8) or np.any(w>CAP+1e-8) or abs(w.sum()-1)>1e-8:raise ValueError("WEIGHT_CONSTRAINT")
    return w
def solve(r,method):
    t,n=r.shape;eq=np.full(n,1/n)
    if method=="equal":return validate_weights(eq)
    if method=="inverse_vol":return validate_weights(capped_proportional(1/np.maximum(r.std(axis=0,ddof=1),.005)))
    if method=="min_variance":
        cov=np.cov(r,rowvar=False,ddof=1)
        cov=.5*cov+.5*np.diag(np.diag(cov))+np.eye(n)*1e-8
        # Scale objective for numerical conditioning; fixed shrinkage.
        scale=max(float(np.trace(cov)/n),1e-8);cov/=scale
        z=minimize(lambda w:w@cov@w,eq,jac=lambda w:2*cov@w,
          method="SLSQP",bounds=[(0,CAP)]*n,constraints=[{"type":"eq","fun":lambda w:w.sum()-1,"jac":lambda w:np.ones(n)}],
          options={"maxiter":150,"ftol":1e-10})
        if not z.success:raise ValueError("MINVAR_HOLD:"+str(z.message))
        return validate_weights(z.x)
    if method=="min_cvar":
        # Empirical 90% CVaR of loss, only matured monthly observations.
        obj=np.r_[np.zeros(n),1.,np.full(t,1/(TAIL*t))]
        A=np.c_[-r,-np.ones(t),-np.eye(t)]
        z=linprog(obj,A_ub=A,b_ub=np.zeros(t),A_eq=np.r_[np.ones(n),0.,np.zeros(t)][None,:],
          b_eq=[1.],bounds=[(0,CAP)]*n+[(None,None)]+[(0,None)]*t,method="highs")
        if not z.success:raise ValueError("CVAR_HOLD:"+str(z.message))
        return validate_weights(z.x[:n])
    raise ValueError(method)
def target_grid(r,b):
    T=len(r)-START;N=r.shape[1]
    out=np.zeros((T,len(CONFIG),N))
    for j,t in enumerate(range(START,len(r))):
        for look in LOOK:
            tr=r[t-look:t];ex=tr-b[t-look:t];ix=choose(ex,"mean",K)
            for method in METHODS:
                w=solve(tr[:,ix],method)
                for guard in GUARDS:out[j,CONFIG.index((look,method,guard)),ix]=w
    assert np.allclose(out.sum(axis=2),1) and out.min()>=-1e-8 and out.max()<=CAP+1e-8
    return out
def simulate(r,b,w,fee_bp):
    T,P,N=w.shape
    h=np.zeros((P,N));cash=np.full(P,BASE);nav=cash.copy();peak=nav.copy()
    guard=np.array([g!="none" for l,m,g in CONFIG]);active=np.zeros(P,bool)
    result={x:np.zeros((T,P)) for x in ("return","nav","matched","cash_fraction","turnover","fee","min_cash")}
    extra={x:np.zeros((T,P)) for x in ("prior_drawdown","target_exposure","hhi","effective_sleeves","guard_active")}
    for t in range(T):
        dd=nav/peak-1
        active=guard&((dd<=-.15)|(active&(dd<-.075)))
        target=w[t]*np.where(active,.5,1.)[:,None]
        h,cash,fee,turn=rebalance(h,cash,target,fee_bp/10000)
        start=h.sum(axis=1)+cash;weights=h/start[:,None]
        result["matched"][t]=weights@b[t];result["cash_fraction"][t]=cash/start
        result["turnover"][t]=turn;result["fee"][t]=fee;result["min_cash"][t]=cash
        invested=weights.sum(axis=1)
        norm=np.divide(weights,invested[:,None],out=np.zeros_like(weights),where=invested[:,None]>0)
        hhi=(norm**2).sum(axis=1)
        extra["prior_drawdown"][t]=dd;extra["target_exposure"][t]=target.sum(axis=1)
        extra["hhi"][t]=hhi;extra["effective_sleeves"][t]=1/hhi;extra["guard_active"][t]=active
        h*=1+r[t];end=h.sum(axis=1)+cash
        if (end<=0).any() or not np.isfinite(end).all():raise ValueError("NAV_HOLD")
        result["return"][t]=end/nav-1;result["nav"][t]=end
        nav=end;peak=np.maximum(peak,nav)
    return result,extra
def name(p):return f"l{p[0]}_{p[1]}_{p[2]}"
def run(p2,p6,out,bench,cost):
    out.mkdir(parents=True,exist_ok=True)
    a,ab=load(p2,"b02",bench,cost);b,bb=load(p6,"b06",bench,cost)
    rows=[];monthly=[]
    dates=MONTHS[START:]
    for cohort,rr,br in [("b02",a,ab),("b06",b,bb),("combined",pd.concat([a,b],axis=1),pd.concat([ab,bb],axis=1))]:
        ids=sorted(rr.columns);r=rr[ids].to_numpy();br=br[ids].to_numpy()
        w=target_grid(r,br)
        for fee in OVERLAY:
            key={"prefix":f"{bench}_c{cost}_{cohort}_f{fee}","rank_benchmark":bench,"underlying_cost_bp":cost,
              "cohort":cohort,"switch_fee_bp":fee,"sleeves":len(ids)}
            result,ext=simulate(r[START:],br[START:],w,fee)
            s,m=record(result,dates,key,[name(p) for p in CONFIG],"risk","matched_equal")
            for j,row in enumerate(s):
                l,method,guard=CONFIG[j];row.update(lookback=l,method=method,guard=guard,
                    mean_effective_sleeves=float(ext["effective_sleeves"][:,j].mean()),
                    guard_months=int(ext["guard_active"][:,j].sum()))
            for j in range(len(CONFIG)):
                for t in range(len(dates)):m[j*len(dates)+t].update({k:float(v[t,j]) for k,v in ext.items()})
            rows+=s;monthly+=m
        print("RISK_OPTIMIZER",bench,cost,cohort,flush=True)
    s=pd.DataFrame(rows);m=pd.DataFrame(monthly)
    assert len(s)==144 and len(m)==11952
    s.to_csv(out/"summary.csv",index=False,float_format="%.12g");m.to_csv(out/"monthly.csv",index=False,float_format="%.12g")
    dump(out/"optimizer_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","benchmark":bench,"cost":cost,"cases":len(s),"monthly_rows":len(m),"sources":{k:list(v) for k,v in SOURCES.items()},"actual_security_switches_verified":0})
    print("RISK_OPTIMIZER_COMPLETE",len(s),len(m),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for x in ("batch02","batch06","out"):p.add_argument("--"+x,type=pathlib.Path,required=True)
    p.add_argument("--benchmark",choices=BENCH,required=True);p.add_argument("--cost",type=int,choices=COSTS,required=True)
    a=p.parse_args();run(a.batch02,a.batch06,a.out,a.benchmark,a.cost)
