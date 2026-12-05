"""Descriptive sensitivity on the previously inspected frozen archive only."""
from __future__ import annotations
import hashlib,json,sys,tempfile,argparse
from pathlib import Path
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"kalman_frozen_candidate_audit"))
import prefix_audit as pa
from candidate_audit import choose,schedule
from bull_expected import CORE,EXCLUDE,verify,DATA_DIGEST,RESULT_DIGEST,bull_gate,split_panel,fit_predict
sys.path.insert(0,str(HERE.parent/"kalman_offline_evaluator"))
from evaluator import UNIVERSE,MODES,COSTS,ASSETS,KEY,CAP,evaluate,metrics,compile_tickets,price_panel

VARIANTS={"ORIGINAL_ALIGNMENT":(0,0),"TRAIN_ONLY":(1,0),"TEST_ONLY":(0,1),"BOTH":(1,1)}
PRIOR_SHA="dfe8d23bbb652392dd2a313895759d877301667075e07e74602e1a9e8365f21f"

def keyset(f):
    return set(f[list(KEY)].itertuples(index=False,name=None))

def cmp(a,b):
    if not a.index.equals(b.index):raise ValueError("index mismatch")
    a,b=a.to_numpy(float),b.to_numpy(float)
    both=np.isfinite(a)&np.isfinite(b)
    return dict(rows=len(a),original_missing=int(np.isnan(a).sum()),aligned_missing=int(np.isnan(b).sum()),
        missing_restored=int((np.isnan(a)&np.isfinite(b)).sum()),new_missing=int((np.isfinite(a)&np.isnan(b)).sum()),
        changed_finite=int((both&~np.isclose(a,b,rtol=1e-12,atol=1e-12)).sum()),
        max_finite_delta=float(np.max(np.abs(a[both]-b[both]))) if both.any() else 0.)

def run(root,prior,output):
    raw=Path(prior).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=PRIOR_SHA:raise ValueError("prior hash")
    previous=json.loads(raw)
    if previous["new_holdout"] or previous["approved_live"] or previous["source_finality_certified"]:raise ValueError("prior scope")
    ref={(r["mode"],r["cost_bp"],r["asset"]):r for r in previous["scenarios"]}
    verify(root/"data",52,DATA_DIGEST);verify(root/"results",135,RESULT_DIGEST)
    import train,portfolio,regime_challenger as bear
    market=root/"data/market";features=root/"data/features"
    names=list(dict.fromkeys(CORE+list(pa.CONTEXT)))
    bars={s:pa.load_bars(pa.market_file(market,s)) for s in names}
    prices={s:x[["open","close"]] for s,x in bars.items()}
    cal=portfolio.validate_sessions(prices)
    if len(cal)!=727 or str(cal[-1].date())!="2026-11-23":raise ValueError("frozen scope")
    # Verify exchange session alignment on the complete SPY history, not just OOS.
    import exchange_calendars as xc
    spyidx=bars["SPY"].index
    ex=xc.get_calendar("XNYS",start=str(spyidx[0].date()),end=str(spyidx[-1].date()))
    full=ex.sessions_in_range(spyidx[0],spyidx[-1])
    if not full.equals(spyidx):raise ValueError("SPY calendar")
    ctx0=pa.context(bars)
    ctx1=pa.context({s:x.reindex(full) for s,x in bars.items()})
    audit={}
    for s in pa.CONTEXT:
        x=bars[s]["close"]
        audit[s]=dict(rows=len(x),nonexchange_rows=int((~x.index.isin(full)).sum()),
            missing_exchange_closes=int(x.reindex(full).isna().sum()))
    comparison={k:{"full":cmp(ctx0[k].reindex(full),ctx1[k]),"evaluation":cmp(ctx0[k].reindex(cal),ctx1[k].reindex(cal))}
                for k in ctx1.columns}
    if comparison["vix_lag"]["evaluation"]["missing_restored"]!=14 or comparison["vix_lag"]["evaluation"]["aligned_missing"]!=0:
        raise ValueError("VIX restoration")
    # Isolate VIX only; all other context and technical indicators stay unchanged.
    frames={}
    oldctx=train.context_frame(market)
    for s in UNIVERSE:
        a=train.feature_frame(s,market,features,oldctx,20.)
        b=a.copy();b["vix_lag"]=ctx1["vix_lag"].reindex(b.index)
        frames[s]=(a,b)
    panel=[]
    for j in (0,1):
        v=[]
        for s in UNIVERSE:
            f=frames[s][j].copy();f["symbol"]=s;f["signal_date"]=f.index;v.append(f)
        panel.append(pd.concat(v,ignore_index=True))
    gates=[]
    for y in (2024,2025,2026):
        a=panel[0].loc[panel[0].signal_date.dt.year.eq(y)&panel[0].net_return.notna()]
        b=panel[1].loc[panel[1].signal_date.dt.year.eq(y)&panel[1].net_return.notna()]
        if not a.index.equals(b.index):raise ValueError("label scope")
        gates.append(dict(year=y,original_bull=int(bull_gate(a).sum()),aligned_bull=int(bull_gate(b).sum()),
            original_bear=int(bear.bear_gate(a).sum()),aligned_bear=int(bear.bear_gate(b).sum()),
            restored_rows=int((a.vix_lag.isna()&b.vix_lag.notna()).sum())))
    dates=schedule(cal)
    marks=price_panel(prices,cal)
    allrows=[];allcounts=[];base_keys={};base_raw={};base_fills={};base_returns={};boot=[];checks=0;folds=[]
    def pack(f,prob,scale):
        return pd.DataFrame(dict(symbol=f.symbol,signal_date=f.signal_date,score=np.asarray(prob,float),
                    scale=np.broadcast_to(scale,len(f)))).reset_index(drop=True)
    for variant,(ti,vi) in VARIANTS.items():
        parts={k:[] for k in ("BULL","BEAR","HALF","FIXED60")}
        for s in UNIVERSE:
            for y in (2024,2025,2026):
                tr,_=train.model_split(frames[s][ti],y)
                _,te=train.model_split(frames[s][vi],y)
                for mode in ("BULL","BEAR"):
                    training=tr if mode=="BULL" else tr.loc[bear.bear_gate(tr)]
                    if len(training)<(252 if mode=="BULL" else 126) or training.net_return.gt(0).nunique()!=2:raise ValueError("training coverage")
                    fitted=train.model().fit(training[train.COLUMNS],training.net_return.gt(0).astype(int))
                    p=pd.Series(fitted.predict_proba(te[train.COLUMNS])[:,1],index=te.index)
                    gate=bull_gate(te) if mode=="BULL" else bear.bear_gate(te)
                    ok=gate&p.ge(.6);v=te.loc[ok].copy();v["symbol"]=s;v["signal_date"]=v.index
                    parts[mode].append(pack(v,p.loc[ok],1.))
                    folds.append(dict(variant=variant,mode=mode,year=y,training=len(training),test=len(te),eligible=int(gate.sum())))
        for y in (2024,2025,2026):
            tr,_=split_panel(panel[ti],y);_,te=split_panel(panel[vi],y)
            p=fit_predict(tr,te[["symbol",*train.COLUMNS]],train.COLUMNS)
            med=float(tr.loc[tr.natr14.gt(0),"natr14"].median())
            for mode,th in (("HALF",0.),("FIXED60",.006)):
                ok=p.ev.gt(th);v=te.loc[ok]
                scale=.5 if mode=="HALF" else np.minimum(1.,med/v.natr14.to_numpy())
                parts[mode].append(pack(v,p.ev.loc[ok],scale))
            folds.append(dict(variant=variant,mode="EV",year=y,training=len(tr),test=len(te),eligible=len(te)))
        sel={}
        for name,frames0 in parts.items():
            f=pd.concat(frames0,ignore_index=True)
            selected=choose(f,dates)
            if not selected.exit_date.le(cal[-1]).all():raise ValueError("unsettled historic scope")
            ks=keyset(selected);rs=set(f[["symbol","signal_date"]].itertuples(index=False,name=None))
            if variant=="ORIGINAL_ALIGNMENT":
                base_keys[name]=ks;base_raw[name]=rs
            old=base_keys[name];oldraw=base_raw[name]
            allcounts.append(dict(variant=variant,sleeve=name,raw=len(f),selected=len(ks),
                raw_added=len(rs-oldraw),raw_removed=len(oldraw-rs),
                selected_added=len(ks-old),selected_removed=len(old-ks),
                new_selection_on_restored_vix_dates=sum(x[1] in cal[ctx0.vix_lag.reindex(cal).isna()] for x in ks-old)))
            sel[name]=selected
        if variant=="ORIGINAL_ALIGNMENT" and [len(sel[k]) for k in ("BULL","BEAR","HALF","FIXED60")]!=[331,74,1589,598]:
            raise ValueError("candidate baseline")
        for mode,bull in zip(MODES,("BULL","HALF","FIXED60")):
            events=[]
            for name,reg in ((bull,"BULL"),("BEAR","BEAR")):
                for v in sel[name].itertuples():
                    events.append(dict(symbol=v.symbol,signal_date=v.signal_date,entry_date=v.entry_date,exit_date=v.exit_date,
                        priority=v.score,scale=v.scale,signal_regime=reg))
            tickets=compile_tickets(events,cal)
            for cost in COSTS:
                for asset in ASSETS:
                    c,h,_=evaluate(tickets,cal,marks,mode,cost,asset);m=metrics(c,h)
                    k=(mode,cost,asset);fk=keyset(h)
                    if variant=="ORIGINAL_ALIGNMENT":
                        r=ref[k]
                        if m["fills"]!=r["fills"] or max(abs(m[x]-r[x]) for x in ("total_return","max_close_drawdown","average_gross_exposure"))>1e-9:
                            raise ValueError("independent baseline")
                        checks+=1;base_fills[k]=fk
                        if asset=="STOCKS":base_returns[k]=c.daily_return.to_numpy()
                    old=ref[k]
                    row=dict(variant=variant,mode=mode,cost_bp=cost,asset=asset,candidates=len(tickets),**m,
                        return_delta=m["total_return"]-old["total_return"],drawdown_delta=m["max_close_drawdown"]-old["max_close_drawdown"],
                        fills_added=len(fk-base_fills[k]),fills_removed=len(base_fills[k]-fk))
                    allrows.append(row)
                    if variant=="BOTH" and asset=="STOCKS":
                        # Paired circular block resampling, descriptive only; preserve common paths.
                        r=np.log1p(c.daily_return.to_numpy());q=np.log1p(base_returns[k]);n=len(r)
                        rng=np.random.default_rng(7312026)
                        ix=(rng.integers(0,n,size=(10000,(n+19)//20,1))+np.arange(20))%n
                        ix=ix.reshape(10000,-1)[:,:n]
                        delta=np.exp(r[ix].sum(axis=1))-np.exp(q[ix].sum(axis=1))
                        boot.append(dict(mode=mode,cost_bp=cost,draws=len(delta),block=20,
                            lower=float(np.quantile(delta,.025)),median=float(np.quantile(delta,.5)),
                            upper=float(np.quantile(delta,.975)),nonpositive=float((delta<=0).mean())))
        print("ALIGNMENT_REPLAY",variant,[len(sel[k]) for k in ("BULL","BEAR","HALF","FIXED60")],flush=True)
    if (checks,len(allrows),len(folds),len(boot))!=(36,144,396,9):raise ValueError("comparison coverage")
    out=dict(schema="kalman-frozen-vix-calendar-sensitivity-v1",research_only=True,new_holdout=False,
        capture_authorized=False,production_writes=False,source_finality_certified=False,approved_live=False,
        sessions=len(cal),frozen_members=187,prior_sha256=PRIOR_SHA,baseline_checks=checks,
        market_context_audit=audit,context_feature_comparison=comparison,gate_rows=gates,candidate_counts=allcounts,
        fold_summary=folds,scenarios=allrows,paired_historical_bootstrap=boot,
        limitations=["Previously inspected adjusted history only; no source certification or new test data.",
        "Four retrospective alignment scenarios isolate training vs evaluation effects; not model selection or an approved policy change.",
        "Only VIX corrected in sensitivities; other features independently audited, no calendar forward fill.",
        "Bootstrap is descriptive historical path sensitivity, not evidence of prospective profitability."])
    Path(output).write_text(json.dumps(out,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("VIX_SENSITIVITY_OK",hashlib.sha256(Path(output).read_bytes()).hexdigest(),flush=True)
    print("CONTEXT",json.dumps({"assets":audit,"features":comparison,"gates":gates},separators=(",",":")),flush=True)
    print("CANDIDATES",json.dumps(allcounts,separators=(",",":")),flush=True)
    print("STOCKS",json.dumps([r for r in allrows if r["asset"]=="STOCKS"],separators=(",",":")),flush=True)
    print("BOOT",json.dumps(boot,separators=(",",":")),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","prior","out"):p.add_argument("--"+k,required=True)
    a=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="vix-audit-") as td:
        pa.configure(a.root,td)
        run(Path(a.root),a.prior,a.out)
