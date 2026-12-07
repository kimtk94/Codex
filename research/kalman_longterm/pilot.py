"""Public-data, retrospective-only Kalman long-horizon candidate. No broker/Drive writes."""
import argparse, concurrent.futures, datetime as dt, hashlib, json, math, pathlib, time, io, zipfile
import numpy as np
import pandas as pd
import requests

START="2010-01-01"
END="2026-12-04"
FIRST_TEST=2017
CORE="SPY QQQ QLD IWM AAPL MSFT AMZN GOOGL META NVDA AMD AVGO MU TSLA PLTR IONQ COIN MSTR JPM XOM".split()
CONTEXT="SMH ^VIX HYG LQD TLT GLD".split()
HORIZONS=(1,4,10,20)
RULES=("benchmark","trend","momentum","mean_reversion","kalman")
COLS=["r1","r5","r20","r60","gap20","gap200","vol20","z20","kalman","spy_r20_lag","vix_lag"]
POLICY={"research_only":True,"scientific_acceptance":"HOLD","live_execution":False,"production_writes":False,"source_independent_certified":False,"start":START,"end":END,"first_test_year":FIRST_TEST,"selection_bias":"2026 fixed universe; retrospective only","price_basis":"vendor retrospective adjustment; not vintage","calendar":"SPY observed dates; provisional, not exchange certification"}

def dump(path,x):
    path.write_text(json.dumps(x,ensure_ascii=True,indent=2,allow_nan=False),encoding="utf-8")
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def slug(s):return s.replace("^","INDEX_")
def epoch(s):return int(pd.Timestamp(s,tz="UTC").timestamp())
def get(url,params=None):
    r=requests.get(url,params=params,timeout=35,headers={"User-Agent":"Mozilla/5.0 (public research data validation)"})
    r.raise_for_status()
    return r

def fetch_symbol(s,root):
    try:
        r=get("https://query1.finance.yahoo.com/v8/finance/chart/"+requests.utils.quote(s,safe=""),{"period1":epoch(START),"period2":epoch("2026-12-05"),"interval":"1d","events":"div,splits"})
        j=r.json()["chart"]["result"][0]
        if j["meta"]["symbol"]!=s:raise ValueError("SYMBOL_MISMATCH")
        idx=pd.to_datetime(j["timestamp"],unit="s",utc=True).tz_convert("America/New_York").tz_localize(None).normalize()
        q=pd.DataFrame(j["indicators"]["quote"][0],index=idx)
        q["adjclose"]=j["indicators"]["adjclose"][0]["adjclose"] if s!="^VIX" else q.close
        q=q.loc[START:END].sort_index()
        if q.index.duplicated().any():raise ValueError("DUPLICATE_SESSION")
        cols=["open","high","low","close","adjclose"]
        ok=q[cols].notna().all(axis=1)&(q[cols]>0).all(axis=1)&(q.high>=q[["open","close","low"]].max(axis=1))&(q.low<=q[["open","close","high"]].min(axis=1))
        bad=int((~ok).sum()); q=q.loc[ok].copy()
        if len(q)<252:raise ValueError("INSUFFICIENT_BARS")
        factor=q.adjclose/q.close
        for c in ["open","high","low","close"]:q["adj_"+c]=q[c]*factor
        p=root/(slug(s)+".csv");q.to_csv(p,index_label="date",float_format="%.12g")
        return {"symbol":s,"status":"RESEARCH_GRADE","rows":len(q),"start":str(q.index.min().date()),"end":str(q.index.max().date()),"invalid_rows":bad,"file":p.name,"sha256":sha(p),"source_response_sha256":hashlib.sha256(r.content).hexdigest()}
    except Exception as e:return {"symbol":s,"status":"HOLD","reason":str(e)[:400]}

def collect(root):
    root.mkdir(parents=True,exist_ok=True)
    rows=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        for x in ex.map(lambda s:fetch_symbol(s,root),CORE+CONTEXT):
            print("DATA",x,flush=True);rows.append(x)
    sources={}
    for key,url in {
        "cboe_vix":"https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
        "fred_rates":"https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10,DGS2",
        "french_daily":"https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_daily_CSV.zip"
    }.items():
        try:
            r=get(url)
            if key=="french_daily":
                if not zipfile.is_zipfile(io.BytesIO(r.content)):raise ValueError("NOT_ZIP")
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    if not any(n.lower().endswith(".csv") for n in z.namelist()):raise ValueError("NO_CSV")
            else:
                df=pd.read_csv(io.BytesIO(r.content))
                if len(df)<2500:raise ValueError("SHORT_CSV")
            p=root/(key+(".zip" if key=="french_daily" else ".csv"));p.write_bytes(r.content)
            sources[key]={"status":"FORMAT_PASS","bytes":len(r.content),"sha256":sha(p),"file":p.name,"url":url,"point_in_time":False if key=="fred_rates" else "NOT_VERIFIED"}
        except Exception as e:sources[key]={"status":"HOLD","reason":str(e)[:400]}
    if (root/"SPY.csv").exists():
        ref=pd.read_csv(root/"SPY.csv",parse_dates=["date"]).date
        for row in rows:
            if row["status"]=="RESEARCH_GRADE":
                d=pd.read_csv(root/row["file"],parse_dates=["date"]).date
                expected=ref[(ref>=d.min())&(ref<=pd.Timestamp(END))]
                row["missing_within_listing_proxy"]=int((~expected.isin(d)).sum())
                row["eval_start_coverage"]=bool(d.min()<=pd.Timestamp("2017-01-01"))
                row["stale_end"]=bool(d.max()<ref.max())
    m={**POLICY,"symbols":rows,"source_probes":sources,"ready":sum(x["status"]=="RESEARCH_GRADE" for x in rows),"required":26}
    dump(root/"data_manifest.json",m)
    print("COLLECT_COMPLETE",m["ready"],"/26",flush=True)
    return m

def kalman(logpx):
    out=np.full(len(logpx),np.nan); x=None; p=None
    F=np.array([[1.,1.],[0.,1.]]); Q=np.diag([1e-5,1e-7]); H=np.array([1.,0.]); R=.0004
    for i,y in enumerate(np.asarray(logpx,float)):
        if not np.isfinite(y):x=None;p=None;continue
        if x is None:x=np.array([y,0.]);p=np.diag([R,1e-4]);continue
        x=F@x;p=F@p@F.T+Q;k=p@H/(H@p@H+R)
        x=x+k*(y-H@x);a=np.eye(2)-np.outer(k,H);p=a@p@a.T+R*np.outer(k,k)
        out[i]=x[1]
    return pd.Series(out,index=logpx.index)

def features(b,spy,vix,h):
    c=b.adj_close;o=b.adj_open
    f=pd.DataFrame(index=b.index)
    for n in (1,5,20,60):f["r"+str(n)]=c.pct_change(n,fill_method=None)
    for n in (20,200):f["gap"+str(n)]=c/c.rolling(n,min_periods=n).mean()-1
    f["vol20"]=f.r1.rolling(20,min_periods=20).std()
    f["z20"]=(c-c.rolling(20,min_periods=20).mean())/c.rolling(20,min_periods=20).std().replace(0,np.nan)
    f["kalman"]=kalman(np.log(c))
    f["spy_r20_lag"]=spy.adj_close.pct_change(20,fill_method=None).shift(1)
    f["vix_lag"]=vix.adj_close.shift(1)
    idx=pd.Series(b.index,index=b.index)
    f["entry_date"]=idx.shift(-1);f["exit_date"]=idx.shift(-h)
    valid=c.notna().rolling(h,min_periods=h).sum().shift(-h).eq(h)
    f["gross"]=(c.shift(-h)/o.shift(-1)-1).where(valid&c.notna())
    f["net"]=f.gross-.002
    return f.replace([np.inf,-np.inf],np.nan)

def logistic(train,test):
    x=train[COLS].to_numpy(float); y=(train.net>0).to_numpy(float)
    m=x.mean(0); sd=x.std(0);sd[sd<1e-10]=1
    x=np.column_stack([np.ones(len(x)),(x-m)/sd]); z=np.column_stack([np.ones(len(test)),(test[COLS].to_numpy(float)-m)/sd])
    w=np.zeros(x.shape[1]); reg=np.diag([0.]+[5.]*(x.shape[1]-1))
    for _ in range(30):
        p=1/(1+np.exp(-np.clip(x@w,-30,30))); d=np.maximum(p*(1-p),1e-8)
        step=np.linalg.solve(x.T@(d[:,None]*x)+reg+np.eye(len(w))*1e-8,x.T@(y-p)-reg@w)
        w+=step
        if np.max(np.abs(step))<1e-7:break
    return 1/(1+np.exp(-np.clip(z@w,-30,30)))

def pred(f,model,years):
    f=f.dropna(subset=COLS+["gross","entry_date","exit_date"]).copy()
    parts=[]
    for year in range(FIRST_TEST,2027):
        lo=pd.Timestamp(f"{year}-01-01");hi=pd.Timestamp(f"{year+1}-01-01")
        test=f[(f.index>=lo)&(f.index<hi)].copy()
        if test.empty:continue
        if model=="logistic":
            train=f[(f.index>=pd.Timestamp(f"{year-years}-01-01"))&(f.index<lo)&(f.exit_date<lo)]
            if len(train)<252 or train.net.gt(0).nunique()<2:continue
            test["score"]=logistic(train,test);test["candidate"]=test.score>=.6
            test["train_count"]=len(train);test["train_last_exit"]=train.exit_date.max()
        else:
            score={"benchmark":pd.Series(1.,index=test.index),"trend":test.gap200,"momentum":test.r20,"mean_reversion":-test.z20-1,"kalman":test.kalman}[model]
            test["score"]=score;test["candidate"]=score>0
            test["train_count"]=0;test["train_last_exit"]=pd.NaT
        parts.append(test)
    return pd.concat(parts) if parts else pd.DataFrame()

def nonoverlap(x):
    keep=[];last=pd.Timestamp("1900-01-01")
    for i,r in x[x.candidate].iterrows():
        if i>last:keep.append(i);last=r.exit_date
    return x.loc[keep]

def stats(x,cost):
    r=x.gross.to_numpy(float)-cost/10000
    if len(r)==0:return {"n":0,"win":None,"mean":None,"profit_factor":None,"p05":None}
    p=r[r>0].sum();l=-r[r<0].sum()
    return {"n":len(r),"win":float(np.mean(r>0)),"mean":float(np.mean(r)),"profit_factor":float(p/l) if l>0 else None,"p05":float(np.quantile(r,.05))}

def load(root):
    m=json.loads((root/"data_manifest.json").read_text())
    b={}
    for r in m["symbols"]:
        if r["status"]!="RESEARCH_GRADE":continue
        p=root/r["file"]
        if sha(p)!=r["sha256"]:raise ValueError("DATA_HASH_MISMATCH")
        b[r["symbol"]]=pd.read_csv(p,index_col="date",parse_dates=True)
    if not {"SPY","^VIX"}.issubset(b):raise ValueError("REQUIRED_CONTEXT_HOLD")
    idx=b["SPY"].index
    return {s:x.reindex(idx) for s,x in b.items()},m

def analyze(root,out,model=None,horizon=None,years=None):
    out.mkdir(parents=True,exist_ok=True);b,m=load(root)
    combos=[(h,rule,0) for h in HORIZONS for rule in RULES]+[(h,"logistic",y) for h in HORIZONS for y in (3,5,7)]
    if model:combos=[x for x in combos if x==(horizon,model,years)]
    elif horizon is not None:combos=[x for x in combos if x[0]==horizon]
    if not combos:raise ValueError("BAD_MATRIX_CELL")
    summaries=[]
    for h in sorted(set(x[0] for x in combos)):
        ff={s:features(b[s],b["SPY"],b["^VIX"],h) for s in CORE if s in b}
        for _,rule,y in [x for x in combos if x[0]==h]:
            pred_rows=[];trades=[]
            for s,f in ff.items():
                p=pred(f,rule,y)
                if p.empty:continue
                p=p.assign(symbol=s,signal_date=p.index)
                pred_rows.append(p)
                trades.append(nonoverlap(p))
            if not pred_rows:continue
            p=pd.concat(pred_rows,ignore_index=True);t=pd.concat(trades,ignore_index=True)
            key=f"{rule}_h{h}_train{y}"
            cols=["symbol","signal_date","entry_date","exit_date","gross","net","score","candidate","train_count","train_last_exit","vol20"]
            p[cols].to_csv(out/(key+"_predictions.csv"),index=False)
            t[cols].to_csv(out/(key+"_trades.csv"),index=False)
            for cost in (20,40,80):
                z={"scenario":key,"horizon":h,"model":rule,"train_years":y,"cost_bp":cost,"symbols":int(p.symbol.nunique()),"first_signal":str(p.signal_date.min().date()),"last_signal":str(p.signal_date.max().date()),"all_oos_rows":len(p),"evaluation_years":int(p.signal_date.dt.year.nunique()),**stats(t,cost)}
                if rule=="logistic":z["brier_all_oos"]=float(np.mean((p.score-p.net.gt(0))**2))
                summaries.append(z)
            per=[]
            for yy,rr in t.groupby(t.signal_date.dt.year):
                per.append({"year":int(yy),**stats(rr,20)})
            dump(out/(key+"_annual.json"),per)
            print("ANALYSIS",key,"predictions",len(p),"selected",len(t),flush=True)
    dump(out/"summary.json",{**POLICY,"data_ready":m["ready"],"cells":len(set(x["scenario"] for x in summaries)),"results":summaries})
    pd.DataFrame(summaries).to_csv(out/"summary.csv",index=False)
    print("ANALYSIS_COMPLETE",len(summaries),flush=True)

def selftest():
    idx=pd.bdate_range("2010-01-01","2020-12-31")
    r=np.random.default_rng(42); c=pd.Series(np.exp(np.cumsum(r.normal(.0002,.01,len(idx))))*100,index=idx)
    b=pd.DataFrame({"adj_close":c,"adj_open":c*.999},index=idx)
    f=features(b,b,b,4);g=features(b.iloc[:600],b.iloc[:600],b.iloc[:600],4)
    np.testing.assert_allclose(f.loc[g.index,COLS],g[COLS],equal_nan=True)
    assert f.entry_date.iloc[300]==idx[301] and f.exit_date.iloc[300]==idx[304]
    assert abs(f.gross.iloc[300]-(c.iloc[304]/(c.iloc[301]*.999)-1))<1e-12
    p=pred(f,"logistic",3)
    assert len(p)>0 and (p.train_last_exit.dt.year<p.index.year).all()
    t=nonoverlap(p.assign(candidate=True));assert all(t.index[i]>t.exit_date.iloc[i-1] for i in range(1,len(t)))
    b2=b.copy();b2.loc[idx[302],"adj_close"]=np.nan
    assert pd.isna(features(b2,b,b,4).gross.iloc[300])
    print("SELFTEST_PASS causal_features,next_open_label,purge,nonoverlap,missing_bar",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("command",choices=["collect","analyze","selftest"]);p.add_argument("--data",type=pathlib.Path,default=pathlib.Path("data"));p.add_argument("--out",type=pathlib.Path,default=pathlib.Path("out"));p.add_argument("--model");p.add_argument("--horizon",type=int);p.add_argument("--years",type=int);a=p.parse_args()
    if a.command=="collect":collect(a.data)
    elif a.command=="analyze":analyze(a.data,a.out,a.model,a.horizon,a.years)
    else:selftest()
