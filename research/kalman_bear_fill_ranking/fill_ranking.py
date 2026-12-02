"""Frozen Bear fill-driven spacing and ranking, historical research only."""
from __future__ import annotations
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd

SOURCE="06c66c0fea6de93eeb581ce856d648d24c0ff942"
DATA_DIGEST="4808dedf3b18883b0c1e3103b6760f5fcc51a1d5bd9def05b754558a06102436"
RESULT_DIGEST="2db1d9628ae6e4b9b7cdf76e60092efab4bb97a3ebdab1bdc1967151ce059d6d"
CORE="SPY QQQ QLD IWM AAPL MSFT AMZN GOOGL META NVDA AMD AVGO MU TSLA PLTR IONQ COIN MSTR JPM XOM".split()
EXCLUDE={"QLD","IONQ","COIN","MSTR"}
KEY=["symbol","signal_date","entry_date","exit_date"]
POLICIES=("RAW","CANDIDATE_GAP1","FILL_GAP0","FILL_GAP1","FILL_GAP2","FILL_GAP3","FILL_GAP5","FILL_GAP10")
RANKS=("SCORE","DELTA1","LOW_NATR","ALPHABET")

def verify(root,n,expected):
    files={}
    for p in sorted(root.rglob("*")):
        if p.is_symlink():raise ValueError("symlink")
        if p.is_file():files[p.relative_to(root).as_posix()]=hashlib.sha256(p.read_bytes()).hexdigest()
    if len(files)!=n or hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest()!=expected:
        raise ValueError("frozen member mismatch")

def keyframe(x):
    x=x.copy()
    for k in KEY[1:]:x[k]=pd.to_datetime(x[k]).dt.strftime("%Y-%m-%d")
    return x

def fillkeys(x):
    return set(map(tuple,keyframe(x)[KEY].itertuples(index=False,name=None))) if len(x) else set()

def candidate_gap1(rows,sessions):
    idx={d:i for i,d in enumerate(sessions)};keep=[]
    for _,g in rows.groupby("symbol",sort=True):
        last=-10**9
        for r in g.sort_values("signal_date").itertuples():
            if idx[r.exit_date]!=idx[r.signal_date]+4:raise ValueError("horizon")
            if idx[r.signal_date]>last:
                keep.append(r.Index);last=idx[r.exit_date]
    return rows.loc[keep].copy()

def score_delta(test,calendar):
    """Never compare scores across distinct annual fits or nonadjacent sessions."""
    p=test.prob.reindex(calendar)
    return p.diff().reindex(test.index)

def rank_value(row,kind):
    val={"SCORE":row.probability,"DELTA1":row.delta1,"LOW_NATR":-row.natr14,"ALPHABET":0.0}[kind]
    return float(val) if np.isfinite(val) else -1e100

def simulate(events,marks,sessions,cap,cost,gap=None,initial=100000.):
    """Independent cash ledger; cooldown is based only on actual completed fills.
    The only information used at entry is signal date, rank and current open marks.
    Source symbols remain lot identities even when all lots use ETF prices.
    """
    if gap is not None and gap<0:raise ValueError("gap")
    idx={d:i for i,d in enumerate(sessions)}
    by={}
    for r in events:
        s,a,b=(idx[r[k]] for k in KEY[1:])
        if not s+1==a or b!=s+4:raise ValueError("event horizon")
        by.setdefault(a,[]).append((r["symbol"],s,b,r["priority"]))
    for v in by.values():
        v.sort(key=lambda x:(-x[3],x[0]))
    cash=float(initial);holds={};exits={};fills=[];rows=[]
    skipped={"already_held":0,"max_positions":0,"insufficient_cash":0,"cooldown":0}
    half=cost/20000.;alloc=1./cap
    for i,dt in enumerate(sessions):
        marked=cash
        for s,p in holds.items():
            op=marks[s][i,0]
            if not np.isfinite(op) or op<=0:raise ValueError("held open")
            marked+=p["qty"]*op
        for s,signal,exit_i,priority in by.get(i,[]):
            if s in holds:
                skipped["already_held"]+=1;continue
            if gap is not None and signal<exits.get(s,-10**9)+gap:
                skipped["cooldown"]+=1;continue
            if len(holds)>=cap:
                skipped["max_positions"]+=1;continue
            op=marks[s][i,0]
            if not np.isfinite(op) or op<=0:raise ValueError("entry open")
            spend=min(marked*alloc,cash)
            if spend<=initial*1e-8:
                skipped["insufficient_cash"]+=1;continue
            qty=spend/(op*(1+half));cash-=spend
            holds[s]=dict(qty=qty,spend=spend,signal=signal,entry=i,exit=exit_i)
        for s,p in list(holds.items()):
            if p["exit"]!=i:continue
            cl=marks[s][i,1]
            if not np.isfinite(cl) or cl<=0:raise ValueError("exit close")
            sale=cl*(1-half)*p["qty"];cash+=sale;pnl=sale-p["spend"]
            fills.append(dict(symbol=s,signal_date=sessions[p["signal"]],entry_date=sessions[p["entry"]],
                              exit_date=dt,entry_notional=p["spend"],net_pnl=pnl,realized_return=pnl/p["spend"]))
            exits[s]=i;del holds[s]
        value=0.
        for s,p in holds.items():
            cl=marks[s][i,1]
            if not np.isfinite(cl) or cl<=0:raise ValueError("held close")
            value+=p["qty"]*cl
        eq=cash+value
        if not np.isfinite(eq) or eq<=0 or cash<-1e-6 or len(holds)>cap:raise ValueError("cash/cap")
        rows.append((eq,cash,value,value/eq,len(holds)))
    c=pd.DataFrame(rows,index=sessions,columns=["equity","cash","invested_market_value","gross_exposure","active_positions"])
    c["daily_return"]=c.equity.pct_change(fill_method=None).fillna(c.equity.iloc[0]/initial-1.)
    c["drawdown"]=c.equity/np.maximum.accumulate(np.maximum(c.equity,initial))-1.
    h=pd.DataFrame(fills)
    if len(holds) or abs(float(h.net_pnl.sum() if len(h) else 0)-(c.equity.iloc[-1]-initial))>1e-5:
        raise ValueError("terminal reconciliation")
    return c,h,skipped

def compare_ledgers(a,b,af,bf):
    if not a.index.equals(b.index) or fillkeys(af)!=fillkeys(bf):raise ValueError("ledger keys")
    err=float((a.equity-b.equity).abs().max())
    if len(af):
        j=keyframe(af).merge(keyframe(bf),on=KEY,validate="one_to_one")
        err=max(err,float((j.net_pnl_x-j.net_pnl_y).abs().max()))
    if err>1e-6 or not a.active_positions.eq(b.active_positions).all():raise ValueError("ledger parity")
    return err

def describe(r):
    return dict(n=len(r),mean=float(r.mean()) if len(r) else None,win=float((r>0).mean()) if len(r) else None,
                severe=int((r<=-.05).sum()))

def diagnostic(frame):
    f=frame.copy();f["r"]=f.gross_return-.002
    valid=f.delta1.notna()
    a=f.loc[valid&f.delta1.gt(0),"r"];b=f.loc[valid&f.delta1.le(0),"r"]
    same=[]
    for _,g in f.loc[valid].groupby("signal_date"):
        u=g.loc[g.delta1.gt(0),"r"];v=g.loc[g.delta1.le(0),"r"]
        if len(u) and len(v):same.append(u.mean()-v.mean())
    ranks={}
    for kind in RANKS:
        ds=[];wins=[]
        for _,g in f.groupby("signal_date"):
            if len(g)<=3:continue
            z=g.assign(priority=[rank_value(r,kind) for r in g.itertuples()]).sort_values(["priority","symbol"],ascending=[False,True])
            top=z.iloc[:3].r;rest=z.iloc[3:].r
            ds.append(float(top.mean()-rest.mean()))
            wins.append(float((top>0).mean()-(rest>0).mean()))
        ranks[kind]=dict(dates=len(ds),top3_minus_rest=float(np.mean(ds)) if ds else None,
                         top3_minus_rest_win=float(np.mean(wins)) if wins else None)
    return dict(delta_valid=int(valid.sum()),delta_missing=int((~valid).sum()),up=describe(a),nonup=describe(b),
                matched_dates=len(same),same_date_difference=float(np.mean(same)) if same else None,ranks=ranks)

def paired_boot(a,b):
    x=np.log1p(a.daily_return.to_numpy());y=np.log1p(b.daily_return.to_numpy());n=len(x)
    rng=np.random.default_rng(42);z=[]
    for _ in range(10):
        ix=((rng.integers(n,size=(1000,int(np.ceil(n/20)),1))+np.arange(20))%n).reshape(1000,-1)[:,:n]
        z.extend(np.expm1(x[ix].sum(axis=1))-np.expm1(y[ix].sum(axis=1)))
    z=np.asarray(z)
    return dict(delta=float(np.expm1(x.sum())-np.expm1(y.sum())),n=len(z),
                p025_p50_p975=np.quantile(z,[.025,.5,.975]).tolist(),nonpositive=float((z<=0).mean()))

def run(root,prior_path):
    data=root/"data";results=root/"results";src=root/"original-source"
    verify(data,52,DATA_DIGEST);verify(results,135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(src),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(src),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    sys.path.insert(0,str(src/"research/kalman_daily20"))
    import train,portfolio,regime_challenger as bear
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
    panels=[];eligible=[];coverage=[]
    for s in CORE:
        frame=train.feature_frame(s,market,features,ctx,20.)
        for y in (2024,2025,2026):
            model,test,_=bear.fit_bear_year(frame,y)
            if model is None:raise ValueError("abstention")
            test=test.copy();test["delta1"]=score_delta(test,sessions[sessions.year==y])
            ok=bear.bear_gate(test)&test.net_return.notna()
            coverage.append(dict(symbol=s,year=y,completed_label_rows=int(test.net_return.notna().sum()),
                bear_gate_rows=int(ok.sum()),rule_qualified_rows=int((bear.rule_gate(test)&test.net_return.notna()).sum()),
                logistic_qualified_rows=int((ok&test.prob.ge(.6)).sum()),bear_model_fit=True))
            t=test.loc[ok].copy();t["symbol"]=s;t["signal_date"]=t.index;t["probability"]=t.prob;t["strategy"]="LOGISTIC";t["regime"]="BEAR"
            eligible.append(t);panels.append(t.loc[t.prob.ge(.6)].copy())
    cv=pd.DataFrame(coverage);priorcv=pd.read_csv(results/"research/regime_challenger/bear_model_coverage.csv")
    j=cv.merge(priorcv,on=["symbol","year"],validate="one_to_one")
    if len(j)!=60 or any(not j[c+"_x"].eq(j[c+"_y"]).all() for c in cv.columns if c not in ("symbol","year")):raise ValueError("coverage parity")
    full=pd.concat(panels,ignore_index=True);e=pd.concat(eligible,ignore_index=True)
    if (len(full),len(e),e.signal_date.nunique(),len(full.loc[~full.symbol.isin(EXCLUDE)]))!=(267,980,49,217):raise ValueError("breadth")
    if full.duplicated(["symbol","signal_date"]).any():raise ValueError("dup signal")
    old=pd.read_csv(results/"research/regime_challenger/bear_oos_trades.csv");old=old[old.candidate_family.eq("BEAR_LOGISTIC")]
    gap1=candidate_gap1(full,sessions)
    jj=keyframe(gap1).merge(keyframe(old),on=KEY,how="outer",indicator=True,validate="one_to_one")
    scoreerr=float((jj.probability_x-jj.probability_y).abs().max());labelerr=float((jj.net_return_x-jj.net_return_y).abs().max())
    if len(jj)!=89 or not jj._merge.eq("both").all() or scoreerr>2e-6 or labelerr>1e-10:raise ValueError("old parity")
    b=Path(prior_path).read_bytes();prior=json.loads(b)
    if prior["schema"]!="kalman-bear-reentry-v1" or prior["source_finality_certified"] or prior["new_holdout"]:raise ValueError("prior scope")
    ref={(r["cohort"],r["cap"],r["cost_bp"],r["etf"],r["mode"]):r for r in prior["scenarios"]}
    if len(ref)!=384:raise ValueError("prior count")
    marks={s:p.reindex(sessions).to_numpy(float) for s,p in prices.items()}
    print("MODEL_PARITY",len(j),len(jj),scoreerr,labelerr,flush=True)
    rows=[];profiles={};stress={};audit=0;maxerr=0.;zero_audit=0;max_zeroerr=0.
    for cohort,ex in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",EXCLUDE)):
        f=full.loc[~full.symbol.isin(ex)].reset_index(drop=True)
        c1=candidate_gap1(f,sessions)
        profiles[cohort]={"eligible":diagnostic(e.loc[~e.symbol.isin(ex)]),"qualified":diagnostic(f),"candidate_gap1":diagnostic(c1)}
        event_map={}
        for mode,sub in (("RAW",f),("CANDIDATE_GAP1",c1)):
            v=portfolio.prepared_events(sub,prices,state,strategy="LOGISTIC",excluded=set())
            rmap={(r.symbol,r.signal_date):r for r in sub.itertuples()}
            for rank in RANKS:
                event_map[(mode,rank)]=[{**r,"priority":rank_value(rmap[(r["symbol"],r["signal_date"])],rank)} for r in v]
        for cap in (3,5):
            for cost in (20,40,80):
                curves={};base_keys={}
                for rank in RANKS:
                    for policy in POLICIES:
                        mode="CANDIDATE_GAP1" if policy=="CANDIDATE_GAP1" else "RAW"
                        gap=int(policy[8:]) if policy.startswith("FILL_GAP") else None
                        ev=event_map[(mode,rank)]
                        for asset in ("STOCKS","SMH"):
                            pm=marks if asset=="STOCKS" else {**marks,**{r["symbol"]:marks["SMH"] for r in ev}}
                            c,h,sk=simulate(ev,pm,sessions,cap,cost,gap)
                            m=portfolio.performance(c)
                            if asset=="STOCKS":keys=fillkeys(h)
                            rows.append(dict(cohort=cohort,cap=cap,cost_bp=cost,asset=asset,policy=policy,rank=rank,
                                candidates=len(ev),fills=len(h),skips=sk,matched_stock_fill_keys=fillkeys(h)==keys,**m))
                            if policy=="RAW":
                                base_keys[(rank,asset)]=(c,h)
                            if policy=="FILL_GAP0":
                                a,af=base_keys[(rank,asset)]
                                max_zeroerr=max(max_zeroerr,compare_ledgers(a,c,af,h));zero_audit+=1
                            if rank=="SCORE" and policy in ("RAW","CANDIDATE_GAP1"):
                                pp=prices if asset=="STOCKS" else {**prices,**{r["symbol"]:prices["SMH"] for r in ev}}
                                a,af,_=portfolio.simulate(ev,pp,sessions,strategy=policy,cohort=cohort,max_positions=cap,allocation=1/cap,round_trip_cost_bps=cost)
                                err=compare_ledgers(a,c,af,h)
                                r=ref[(cohort,cap,cost,asset,"GAP1" if policy=="CANDIDATE_GAP1" else "RAW")]
                                if len(h)!=r["fills"] or any(abs(m[k]-r[k])>1e-10 for k in ("total_return","max_close_drawdown","average_gross_exposure")):raise ValueError("prior replay")
                                audit+=1;maxerr=max(maxerr,err)
                            if (cohort,cap,cost,asset)==("EXCLUDE_HIGH_RISK",5,20,"STOCKS"):
                                curves[(policy,rank)]=c
                if curves:
                    comparisons=[(("FILL_GAP1","SCORE"),("CANDIDATE_GAP1","SCORE")),
                                 (("FILL_GAP2","SCORE"),("FILL_GAP1","SCORE"))]
                    comparisons += [(("CANDIDATE_GAP1",rank),("CANDIDATE_GAP1","SCORE")) for rank in RANKS[1:]]
                    stress={"/".join(a)+" minus "+"/".join(b):paired_boot(curves[a],curves[b]) for a,b in comparisons}
        print("COHORT_DONE",cohort,json.dumps(profiles[cohort],allow_nan=False,separators=(",",":")),flush=True)
    if (len(rows),audit,zero_audit,len(stress))!=(768,48,96,5):raise ValueError("scenario count")
    return dict(schema="kalman-bear-fill-ranking-v1",research_only=True,approved_live=False,production_writes=False,new_holdout=False,
                source_finality_certified=False,source_sha=SOURCE,member_digests=[DATA_DIGEST,RESULT_DIGEST],
                prior_sha256=hashlib.sha256(b).hexdigest(),model_folds=60,original_keys=89,score_error=scoreerr,label_error=labelerr,
                eligible_pool=980,full_candidates=267,sessions=727,gate_dates=49,
                prior_parity=audit,prior_max_ledger_error=maxerr,zero_gap_parity=zero_audit,zero_gap_max_error=max_zeroerr,
                profiles=profiles,stress=stress,scenarios=rows,
                limitations=["Historical inspected data, not prospective. Source/PIT/listing HOLD; 49 eligible dates.",
                "Actual-fill gap compares new signal date with last completed simulated exit; candidate gap1 uses retained candidate scheduled exit.",
                "Rank controls fixed before replay; annual-fit delta resets at year boundaries and missing adjacent sessions.",
                "Candidate labels gross minus 20bp; cash uses symmetric friction. Top3-versus-rest diagnostics are descriptive.",
                "ETF lots preserve source-symbol identity. No new strategy selection or live change."])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args();r=run(Path(a.root),a.prior)
    Path(a.out).write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("FILL_RANKING_REPLAY_OK",len(r["scenarios"]),r["prior_parity"],r["zero_gap_parity"],r["prior_max_ledger_error"],flush=True)
