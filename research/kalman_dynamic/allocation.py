"""Research-only monthly fund-of-simulated-sleeves; no underlying trade execution."""
import argparse,hashlib,json,pathlib,sys
import numpy as np
import pandas as pd
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_adaptive"))
from cross_batch import SOURCES,MONTHS,BENCH,COHORTS,COSTS,LOOKBACKS,RANKS,TOPS,POLICY,dump,sha
WEIGHTS=("equal","inv_vol")
RISK=("full","half_if_negative")
OVERLAY=(0,20,80)
POLICIES=[(l,r,k,w,g) for l in LOOKBACKS for r in RANKS for k in TOPS for w in WEIGHTS for g in RISK]
NESTED=("mean","risk_scaled")
START=36
NEST_START=24
BASE=100000.
assert len(POLICIES)==48

def load(path,tag,bench,cost):
    hs,hm,n=SOURCES[tag]
    if sha(path/"summary.csv")!=hs or sha(path/"monthly.csv")!=hm:raise ValueError("SOURCE_HASH_HOLD")
    s=pd.read_csv(path/"summary.csv");m=pd.read_csv(path/"monthly.csv")
    assert len(s)==n and s.id.is_unique
    ids=sorted(s.loc[s.cost_bp==cost,"id"])
    assert len(ids)==n//3
    m=m[m.id.isin(ids)&(m.month<"2026-12")]
    assert len(m)==119*len(ids) and not m.duplicated(["id","month"]).any()
    r=m.pivot(index="month",columns="id",values="return").reindex(columns=ids)
    b=m.pivot(index="month",columns="id",values="matched_"+bench).reindex(index=r.index,columns=ids)
    r.index=pd.PeriodIndex(r.index,freq="M");b.index=r.index
    assert r.index.equals(MONTHS) and np.isfinite(r.to_numpy()).all() and np.isfinite(b.to_numpy()).all()
    assert (r.to_numpy()>-1).all() and (b.to_numpy()>-1).all()
    r.columns=[tag+":"+i for i in ids];b.columns=r.columns
    return r,b

def choose(train,method,k):
    score=train.mean(axis=0)
    if method=="risk_scaled":
        sd=train.std(axis=0,ddof=1);score=np.divide(score,sd,out=np.full_like(score,-np.inf),where=sd>1e-12)
    order=np.argsort(-score,kind="stable")
    if np.isfinite(score[order]).sum()<k:raise ValueError("RANK_SUPPORT")
    return order[:k]

def targets(r,b):
    """Rows for month t use only months < t. IDs sorted before use."""
    assert r.shape==b.shape and len(r)>START
    N=r.shape[1];T=len(r)-START
    out=np.zeros((T,len(POLICIES),N))
    for j,t in enumerate(range(START,len(r))):
        for i,(look,method,k,weight,risk) in enumerate(POLICIES):
            tr=r[t-look:t];ex=tr-b[t-look:t]
            ix=choose(ex,method,k)
            v=np.ones(k) if weight=="equal" else 1/np.maximum(tr[:,ix].std(axis=0,ddof=1),.005)
            fraction=.5 if risk=="half_if_negative" and ex[:,ix].mean()<=0 else 1.
            out[j,i,ix]=fraction*v/v.sum()
    return out

def rebalance(holdings,cash,target,rate):
    """Exact hypothetical simultaneous month-boundary transfers; fees on gross traded dollars."""
    nav=holdings.sum(axis=1)+cash
    assert np.all(nav>0) and np.all(target>=0) and np.all(target.sum(axis=1)<=1+1e-12)
    fee=np.zeros(len(nav))
    for _ in range(12):
        desired=target*(nav-fee)[:,None]
        fee=rate*np.abs(desired-holdings).sum(axis=1)
    desired=target*(nav-fee)[:,None]
    traded=np.abs(desired-holdings).sum(axis=1)
    assert np.allclose(fee,rate*traded,rtol=1e-10,atol=1e-8)
    remaining=nav-fee-desired.sum(axis=1)
    assert (remaining>=-1e-7).all()
    remaining=np.maximum(remaining,0.)
    assert np.allclose(desired.sum(axis=1)+remaining+fee,nav,atol=1e-7,rtol=1e-12)
    return desired,remaining,fee,traded/nav

def simulate(r,b,w,fee_bp,hold=False):
    T,P,N=w.shape
    assert r.shape==b.shape==(T,N)
    h=np.zeros((P,N));cash=np.full(P,BASE);nav=cash.copy()
    result={x:np.zeros((T,P)) for x in ("return","nav","matched","cash_fraction","turnover","fee","min_cash")}
    for t in range(T):
        if hold and t:
            fee=np.zeros(P);turn=np.zeros(P)
        else:h,cash,fee,turn=rebalance(h,cash,w[t],fee_bp/10000)
        net_start=h.sum(axis=1)+cash
        actual_weight=h/net_start[:,None]
        result["matched"][t]=actual_weight@b[t]
        result["cash_fraction"][t]=cash/net_start
        result["turnover"][t]=turn;result["fee"][t]=fee;result["min_cash"][t]=cash
        h*=1+r[t]
        end=h.sum(axis=1)+cash
        assert np.isfinite(end).all() and (end>0).all()
        result["return"][t]=end/nav-1;result["nav"][t]=end;nav=end
    return result

def nested_targets(w,shadows,baseline,dates):
    """Annual selector uses prior 24 months of standalone shadow-policy results.
    Replay selected policy's target weights in a new ledger; never splice NAV paths."""
    a=shadows["return"]-baseline["return"]
    out=np.zeros((len(dates)-NEST_START,len(NESTED),w.shape[2]))
    audit=[];chosen=None
    for t in range(NEST_START,len(dates)):
        if chosen is None or dates[t].month==1:
            tr=a[t-NEST_START:t]
            chosen=[int(choose(tr,m,1)[0]) for m in NESTED]
            for m,i in zip(NESTED,chosen):
                audit.append({"method":m,"test_year":int(dates[t].year),"train_first":str(dates[t-NEST_START]),
                              "train_last":str(dates[t-1]),"test_first":str(dates[t]),"chosen_policy_index":i,
                              "chosen_policy":policy_name(POLICIES[i])})
        out[t-NEST_START]=w[t,chosen]
    return out,audit

def policy_name(p):
    l,r,k,w,g=p;return f"l{l}_{r}_k{k}_{w}_{g}"

def record(res,dates,key,names,kind,baseline_kind):
    rows=[];monthly=[]
    for j,name in enumerate(names):
        ident=key["prefix"]+"__"+kind+"__"+name
        nav=res["nav"][:,j];ret=res["return"][:,j];m=res["matched"][:,j]
        v=np.r_[BASE,nav];dd=float((v/np.maximum.accumulate(v)-1).min())
        rows.append({**key,"id":ident,"kind":kind,"policy":name,"months":len(dates),"baseline_kind":baseline_kind,
                     "return":float(nav[-1]/BASE-1),"cagr":float((nav[-1]/BASE)**(12/len(dates))-1),"monthly_mdd":dd,
                     "matched_return":float(np.prod(1+m)-1),"mean_cash_fraction":float(res["cash_fraction"][:,j].mean()),
                     "turnover_sum":float(res["turnover"][:,j].sum()),"fee_total":float(res["fee"][:,j].sum()),
                     "min_cash":float(res["min_cash"][:,j].min()),"scientific_status":"HOLD"})
        for t,date in enumerate(dates):
            monthly.append({"id":ident,"month":str(date),"return":float(ret[t]),"nav":float(nav[t]),
                            "matched":float(m[t]),"cash_fraction":float(res["cash_fraction"][t,j]),
                            "turnover":float(res["turnover"][t,j]),"fee":float(res["fee"][t,j])})
    return rows,monthly

def run(p2,p6,out,bench,cost):
    out.mkdir(parents=True,exist_ok=True)
    a,ab=load(p2,"b02",bench,cost);b,bb=load(p6,"b06",bench,cost)
    rows=[];monthly=[];audit=[]
    dates=MONTHS[START:];nd=dates[NEST_START:]
    for cohort,rr,br in [("b02",a,ab),("b06",b,bb),("combined",pd.concat([a,b],axis=1),pd.concat([ab,bb],axis=1))]:
        ids=sorted(rr.columns);r=rr[ids].to_numpy(float);bench_r=br[ids].to_numpy(float)
        w=targets(r,bench_r);N=r.shape[1];T=len(dates)
        eq=np.full((T,1,N),1/N);z=r[START:];bz=bench_r[START:]
        for fee in OVERLAY:
            key={"prefix":f"{bench}_c{cost}_{cohort}_f{fee}","rank_benchmark":bench,"underlying_cost_bp":cost,
                 "cohort":cohort,"switch_fee_bp":fee,"sleeves":N}
            dyn=simulate(z,bz,w,fee)
            static=simulate(z,bz,eq,fee);hold=simulate(z,bz,eq,fee,hold=True)
            nw,na=nested_targets(w,dyn,static,dates)
            nested=simulate(z[NEST_START:],bz[NEST_START:],nw,fee)
            nstatic=simulate(z[NEST_START:],bz[NEST_START:],eq[NEST_START:],fee)
            for result,ds,names,kind,baseline in [
                (dyn,dates,[policy_name(x) for x in POLICIES],"dynamic","static_equal"),
                (static,dates,["equal"],"static_equal","static_equal"),
                (hold,dates,["hold"],"static_hold","static_equal"),
                (nested,nd,list(NESTED),"nested","nested_static"),
                (nstatic,nd,["equal"],"nested_static","nested_static")]:
                s,m=record(result,ds,key,names,kind,baseline);rows+=s;monthly+=m
            audit.extend({**key,**x} for x in na)
        print("DYNAMIC_COHORT",bench,cost,cohort,N,flush=True)
    s=pd.DataFrame(rows);m=pd.DataFrame(monthly);n=pd.DataFrame(audit)
    assert len(s)==477 and len(m)==38943 and len(n)==90
    s.to_csv(out/"summary.csv",index=False,float_format="%.12g")
    m.to_csv(out/"monthly.csv",index=False,float_format="%.12g")
    n.to_csv(out/"nested_choices.csv",index=False)
    dump(out/"allocation_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","benchmark":bench,"underlying_cost_bp":cost,
      "counts":{"summary":len(s),"monthly":len(m),"nested_choices":len(n)},"sources":{k:list(v) for k,v in SOURCES.items()},
      "first_month":str(dates[0]),"last_month":str(dates[-1]),"nested_first":str(nd[0]),
      "source_snapshots_differ":True,"sleeves_are_hypothetical":True,"actual_security_switches_verified":0})
    print("ALLOCATION_COMPLETE",bench,cost,len(s),len(m),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for x in ("batch02","batch06","out"):p.add_argument("--"+x,type=pathlib.Path,required=True)
    p.add_argument("--benchmark",choices=BENCH,required=True);p.add_argument("--cost",type=int,choices=COSTS,required=True)
    a=p.parse_args();run(a.batch02,a.batch06,a.out,a.benchmark,a.cost)
