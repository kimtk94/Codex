"""Batch04 daily execution envelopes. Research only; no broker/production writes."""
import argparse, concurrent.futures, json, pathlib, sys
import numpy as np
import pandas as pd
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/"kalman_longterm"))
from pilot import load,features,logistic,dump,sha,CORE,COLS,POLICY

SYMBOLS=[s for s in CORE if s!="IONQ"]
MODELS=("benchmark","trend","momentum","mean_reversion","kalman","logistic7")
HORIZONS=(4,10,20)
ENTRIES={"next_open":((1,"open",1.),),"next_close":((1,"close",1.),),"two_open_tranches":((1,"open",.5),(2,"open",.5))}
EXITS=("time","fixed_stop_first","fixed_target_first","vol15_stop_first","vol15_target_first","vol20_stop_first","vol20_target_first")
COSTS=(20,40,80)
NOTIONALS=(5000,25000,100000)
YEARS=tuple(range(2017,2027))
CAP=.01
IMPACT=.5
EVAL_START=pd.Timestamp("2017-01-01")

def signal_mask(f,model):
    # Evaluation signals depend only on available features; no label-based test filtering.
    z=f.dropna(subset=COLS).copy()
    score=pd.Series(np.nan,index=f.index)
    test=z[z.index>=EVAL_START]
    if model=="logistic7":
        for year in YEARS:
            lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
            a=z[(z.index>=pd.Timestamp(f"{year-7}-01-01"))&(z.index<lo)&(z.exit_date<lo)].dropna(subset=["gross","net"])
            b=z[(z.index>=lo)&(z.index<hi)]
            if len(b)==0 or len(a)<252 or a.net.gt(0).nunique()<2:continue
            assert a.exit_date.max()<b.index.min()
            score.loc[b.index]=logistic(a,b)-.60
    else:
        score.loc[test.index]={"benchmark":pd.Series(1.,index=test.index),"trend":test.gap200,"momentum":test.r20,"mean_reversion":-test.z20-1,"kalman":test.kalman}[model]
    return score.gt(0) if model!="logistic7" else score.ge(0)&score.notna()

def fixed_intents(mask,eligible,h):
    # Same prescheduled spacing for every entry and exit rule. No early-exit recycling.
    chosen=[];last=-h-1
    for i in np.flatnonzero(np.asarray(mask)&np.asarray(eligible)):
        if i>last+h:chosen.append(i);last=i
    return np.array(chosen,dtype=int)

def path_arrays(b,h,model):
    paths=[];sig_year=[];adv=[];sigma=[];symbols=[];coverage=[]
    for s in SYMBOLS:
        x=b[s]
        f=features(x,b["SPY"],b["^VIX"],h)
        mask=signal_mask(f,model).to_numpy(bool)
        dv=(x["close"]*x["volume"]).where(x.volume>0)
        ad=dv.rolling(20,min_periods=20).median()
        sv=f.vol20
        eligible=(ad.gt(0)&sv.gt(0)).to_numpy(copy=True)
        eligible[-h:]=False
        ix=fixed_intents(mask,eligible,h)
        arr=x[["adj_open","adj_high","adj_low","adj_close"]].to_numpy(float)
        idx=ix[:,None]+np.arange(1,h+1)[None,:]
        a=arr[idx]
        good=np.isfinite(a).all(axis=(1,2))&(a>0).all(axis=(1,2))
        if len(a):
            good &= (a[:,:,1]>=np.maximum(a[:,:,0],a[:,:,3])).all(axis=1)&(a[:,:,2]<=np.minimum(a[:,:,0],a[:,:,3])).all(axis=1)&(a[:,:,1]>=a[:,:,2]).all(axis=1)
        # Do not replace unresolved intents with later favorable trades.
        coverage.append({"symbol":s,"intents":len(ix),"valid_paths":int(good.sum()),"unresolved":int((~good).sum())})
        if not good.all():raise ValueError(f"COMMON_PATH_HOLD {s} {model} {h} {int((~good).sum())}")
        paths.append(a);sig_year.extend(x.index[ix].year.tolist());adv.extend(ad.iloc[ix].tolist());sigma.extend(sv.iloc[ix].tolist());symbols.extend([s]*len(ix))
    return np.concatenate(paths,axis=0),np.array(sig_year),np.array(adv,float),np.array(sigma,float),np.array(symbols),coverage

def leg(path,sigma,h,start,kind,exit_rule):
    # path[:,0] is next session after signal. Entry on close cannot use that day's high/low.
    k=start-1; col=0 if kind=="open" else 3
    entry=path[:,k,col]; n=len(path)
    end=path[:,-1,3].copy();day=np.full(n,h-1,int)
    reason=np.zeros(n,np.int8) # 0 time, 1 stop, 2 target
    ambiguous=np.zeros(n,bool)
    if exit_rule=="time":return end/entry-1,day,reason,ambiguous
    stop_first=exit_rule.endswith("stop_first")
    if exit_rule.startswith("fixed"):dist=np.full(n,.03)
    elif exit_rule.startswith("vol15"):dist=np.clip(1.5*sigma*np.sqrt(h),.005,.25)
    elif exit_rule.startswith("vol20"):dist=np.clip(2.*sigma*np.sqrt(h),.005,.25)
    else:raise ValueError(exit_rule)
    stop=entry*(1-dist);target=entry*(1+2*dist)
    active=np.ones(n,bool)
    for j in range(k+(kind=="close"),h):
        o,hi,lo,_=path[:,j,:].T
        # Opening gap before any intraday barrier. Stop gap filled at open;
        # favorable target gap receives target only, a conservative proxy.
        gs=active&(o<=stop);gt=active&(o>=target)
        end[gs]=o[gs];day[gs]=j;reason[gs]=1
        end[gt]=target[gt];day[gt]=j;reason[gt]=2
        active &= ~(gs|gt)
        hs=active&(lo<=stop);ht=active&(hi>=target)
        both=hs&ht;ambiguous|=both
        take_stop=hs if stop_first else hs&~ht
        take_target=ht&~hs if stop_first else ht
        end[take_stop]=stop[take_stop];day[take_stop]=j;reason[take_stop]=1
        end[take_target]=target[take_target];day[take_target]=j;reason[take_target]=2
        active &= ~(hs|ht)
    return end/entry-1,day,reason,ambiguous

def legs_for(path,sigma,h,entry,exit_rule):
    return [(frac,*leg(path,sigma,h,k,kind,exit_rule)) for k,kind,frac in ENTRIES[entry]]

def outcome(legs,adv,sigma,notional,cost):
    # Total intended notional capped at 1% trailing median dollar volume, prior to entry.
    # Fixed proxy uses signal-time volatility/ADV for both sides, not realized volume.
    fill=np.minimum(1.,CAP*adv/notional)
    net=np.zeros(len(fill));gross=np.zeros(len(fill));fees=np.zeros(len(fill))
    duration=np.zeros(len(fill));amb=np.zeros(len(fill),bool)
    stop=np.zeros(len(fill));target=np.zeros(len(fill))
    for fraction,r,day,reason,ambiguity in legs:
        invested=fill*fraction
        amount=notional*invested
        slippage=np.minimum(.025,IMPACT*sigma*np.sqrt(amount/adv))
        side=cost/20000+slippage
        # Entry fee on original notional; exit fee on actual gross proceeds.
        cost_r=side*(2+r)
        gross+=invested*r;fees+=invested*cost_r;net+=invested*(r-cost_r)
        duration+=fraction*(day+1);amb|=ambiguity
        stop+=fraction*(reason==1);target+=fraction*(reason==2)
    assert np.isfinite(net).all() and np.all(fill<=1+1e-12)
    return net,gross,fees,fill,duration,amb,stop,target

def metric(net,gross,fees,fill,duration,amb,stop,target,reference):
    if not len(net):raise ValueError("NO_INTENTS")
    q=float(np.quantile(net,.05));neg=-net[net<0].sum()
    return {"n":len(net),"mean_net_intended":float(net.mean()),"mean_gross_intended":float(gross.mean()),"mean_cost_intended":float(fees.mean()),"mean_net_invested":float(net.sum()/fill.sum()),"win":float((net>0).mean()),"p05":q,"es05":float(net[net<=q].mean()),"profit_factor":float(net[net>0].sum()/neg) if neg>0 else None,"average_fill_fraction":float(fill.mean()),"capacity_limited":int((fill<1-1e-12).sum()),"ambiguous_intents":int(amb.sum()),"stop_fraction":float(stop.mean()),"target_fraction":float(target.mean()),"weighted_exit_session":float(duration.mean()),"paired_delta_open_time":float((net-reference).mean())}

def run_group(data,out,h,model):
    b,m=load(data)
    if m["ready"]!=26 or any(r.get("missing_within_listing_proxy",0)!=0 or r.get("stale_end",False) for r in m["symbols"]):raise ValueError("DATA_COVERAGE_HOLD")
    path,year,adv,sigma,symbols,cov=path_arrays(b,h,model)
    cached={(e,x):legs_for(path,sigma,h,e,x) for e in ENTRIES for x in EXITS}
    ref={(n,c):outcome(cached["next_open","time"],adv,sigma,n,c)[0] for n in NOTIONALS for c in COSTS}
    rows=[];annual=[];pair=[]
    for entry in ENTRIES:
        for ex in EXITS:
            for n in NOTIONALS:
                for cost in COSTS:
                    result=outcome(cached[entry,ex],adv,sigma,n,cost)
                    baseline=ref[n,cost]
                    ident=f"{model}_h{h}__{entry}__{ex}__n{n}__c{cost}"
                    key={"id":ident,"horizon":h,"model":model,"entry":entry,"exit":ex,"notional":n,"cost_bp":cost}
                    rows.append({**key,**metric(*result,baseline),"scientific_status":"HOLD"})
                    for y in YEARS:
                        mask=year==y
                        if not mask.any():raise ValueError("YEAR_SUPPORT_HOLD")
                        annual.append({**key,"year":y,**metric(*(v[mask] for v in result),baseline[mask])})
                    if ex.endswith("stop_first"):
                        other=ex.replace("stop_first","target_first")
                        up=outcome(cached[entry,other],adv,sigma,n,cost)[0]
                        low=result[0]
                        if np.any(up<low-1e-10):raise AssertionError("AMBIGUITY_ORDER")
                        pair.append({"model":model,"horizon":h,"entry":entry,"barrier":ex.removesuffix("_stop_first"),"notional":n,"cost_bp":cost,"n":len(low),"different_paths":int((up>low+1e-10).sum()),"mean_envelope_width":float((up-low).mean()),"max_envelope_width":float((up-low).max()),"scientific_status":"HOLD"})
    dest=out/f"{model}_h{h}";dest.mkdir(parents=True,exist_ok=True)
    for name,r in [("summary",rows),("annual",annual),("ambiguity",pair)]:pd.DataFrame(r).to_csv(dest/(name+".csv"),index=False,float_format="%.12g")
    dump(dest/"coverage.json",{"model":model,"horizon":h,"intents":len(path),"symbols":cov,"input_manifest_sha256":sha(data/"data_manifest.json")})
    print("EXECUTION",model,h,len(path),len(rows),len(pair),flush=True)
    return dest.name

def run(data,out,workers,smoke):
    out.mkdir(parents=True,exist_ok=True)
    combos=[(h,m) for h in HORIZONS for m in MODELS]
    if smoke:keys=[run_group(data,out,4,"logistic7")]
    else:
        keys=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for f in concurrent.futures.as_completed([ex.submit(run_group,data,out,h,m) for h,m in combos]):keys.append(f.result())
    for name in ("summary","annual","ambiguity"):
        a=pd.concat([pd.read_csv(out/k/(name+".csv")) for k in sorted(keys)],ignore_index=True)
        a.to_csv(out/(name+".csv"),index=False,float_format="%.12g")
    cover=[json.loads((out/k/"coverage.json").read_text()) for k in sorted(keys)]
    n=len(pd.read_csv(out/"summary.csv"))
    assert n==len(keys)*189 and len({r["input_manifest_sha256"] for r in cover})==1
    dump(out/"execution_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","groups":len(keys),"cases":n,"annual_rows":n*10,"ambiguity_cells":len(keys)*81,"coverage":cover,"input_manifest_sha256":sha(data/"data_manifest.json"),"raw_paths_published":False,"excluded_identity":["IONQ"],"model_limit":"daily OHLC path envelope, not actual fills; trade intent not cash-constrained portfolio"})
    print("EXECUTION_COMPLETE",n,flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--data",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);p.add_argument("--workers",type=int,default=4);p.add_argument("--smoke",action="store_true");a=p.parse_args()
    run(a.data,a.out,a.workers,a.smoke)
