"""Offline prefix-invariance audit of previously inspected, adjusted historical data."""
from __future__ import annotations
import hashlib,json,subprocess,sys
from pathlib import Path
import numpy as np
import pandas as pd
import talib
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"kalman_bull_expected_return"))
from bull_expected import CORE,DATA_DIGEST,RESULT_DIGEST,SOURCE,verify

def configure(root, indicator_stage):
    """Load the exact committed producer, even from a sparse historical checkout."""
    global ROOT,SRC,train,portfolio,load_bars,market_file,feature_file,COLS,build_talib_features
    ROOT=Path(root).resolve(strict=True)
    SRC=ROOT/"original-source"
    if subprocess.check_output(["git","-C",str(SRC),"rev-parse","HEAD"],text=True).strip()!=SOURCE:
        raise ValueError("source")
    if subprocess.check_output(["git","-C",str(SRC),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20","kalman-toss-gateway/engine/features_v2_002"],text=True).strip():
        raise ValueError("dirty source")
    stage=Path(indicator_stage)/"frozen_indicator";stage.mkdir()
    base="kalman-toss-gateway/engine/features_v2_002/"
    pins={"talib_features.py":"e55182b00224074fcd5be05e049d47496890d58e",
          "registry.py":"16ca0756a30a59389924f0d3113266a6e1a3a784"}
    for n,expected in pins.items():
        raw=subprocess.check_output(["git","-C",str(SRC),"show",SOURCE+":"+base+n])
        blob=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
        if blob!=expected:raise ValueError("indicator source mismatch")
        (stage/n).write_bytes(raw)
    sys.path.insert(0,str(stage.parent))
    from frozen_indicator.talib_features import build_talib_features
    sys.path.insert(0,str(SRC/"research/kalman_daily20"))
    import train,portfolio
    from daily20 import load_bars,market_file,feature_file
    COLS=train.COLUMNS

CONTEXT=("SPY","QQQ","SMH","^VIX","HYG","LQD","TLT","GLD")
IND={"rsi14":"talib_v2_rsi14","macd_hist":"talib_v2_macd_hist","adx14":"talib_v2_adx14",
     "natr14":"talib_v2_natr14","roc10":"talib_v2_roc10","bb_pctb":"talib_v2_bb_pctb"}
ATOL=1e-7
RTOL=1e-10
def context(bars):
    close={s:bars[s]["close"] for s in CONTEXT};spy=close["SPY"]
    return pd.DataFrame({"spy_mom5_lag":spy.pct_change(5,fill_method=None).shift(1),
      "spy_above200_lag":(spy>spy.rolling(200).mean()).astype(float).shift(1),
      "qqq_mom5_lag":close["QQQ"].pct_change(5,fill_method=None).shift(1),
      "smh_relative_lag":(close["SMH"]/spy).pct_change(10,fill_method=None).shift(1),
      "credit_mom5_lag":(close["HYG"]/close["LQD"]).pct_change(5,fill_method=None).shift(1),
      "vix_lag":close["^VIX"].shift(1),"tlt_mom5_lag":close["TLT"].pct_change(5,fill_method=None).shift(1),
      "gld_mom5_lag":close["GLD"].pct_change(5,fill_method=None).shift(1)})
def normalized(frame):
    f=frame.copy()
    f["date"]=pd.to_datetime(f.timestamp,utc=True).dt.tz_localize(None).dt.normalize()
    if f.date.duplicated().any():raise ValueError("duplicate dates")
    return f.set_index("date").sort_index()
def predictors(x,indicators,ctx):
    """Independent predictor-only assembly; no outcome or forward-date columns."""
    c=x.close.astype(float);v=x.volume.astype(float);out=pd.DataFrame(index=x.index)
    for d in (1,5,20):out[f"ret{d}"]=c.pct_change(d,fill_method=None)
    for d in (20,50,200):out[f"sma{d}_gap"]=c/c.rolling(d).mean()-1.
    out["volume_z20"]=(v-v.rolling(20).mean())/v.rolling(20).std().replace(0,np.nan)
    for name,k in IND.items():out[name]=pd.to_numeric(indicators[k],errors="coerce").reindex(x.index)
    for name in ctx.columns:out[name]=ctx[name].reindex(x.index)
    if list(out.columns)!=COLS:raise ValueError("predictor schema")
    return out.replace([np.inf,-np.inf],np.nan)
def compare(a,b,agg):
    if not a.index.equals(b.index) or list(a.columns)!=list(b.columns):raise ValueError("alignment")
    for k in a.columns:
        x=a[k].to_numpy(float);y=b[k].to_numpy(float)
        ok=np.isfinite(x)&np.isfinite(y);missing=np.isnan(x)^np.isnan(y)
        err=np.abs(x[ok]-y[ok]);z=agg.setdefault(k,dict(cells=0,finite_pairs=0,missing_mismatch=0,tolerance_fail=0,max_abs_error=0.))
        z["cells"]+=len(x);z["finite_pairs"]+=int(ok.sum());z["missing_mismatch"]+=int(missing.sum())
        z["tolerance_fail"]+=int((~np.isclose(x,y,rtol=RTOL,atol=ATOL,equal_nan=True)).sum())
        if len(err):z["max_abs_error"]=max(z["max_abs_error"],float(err.max()))
def totals(x):
    return dict(cells=sum(r["cells"] for r in x.values()),finite_pairs=sum(r["finite_pairs"] for r in x.values()),
        missing_mismatch=sum(r["missing_mismatch"] for r in x.values()),tolerance_fail=sum(r["tolerance_fail"] for r in x.values()),
        max_abs_error=max((r["max_abs_error"] for r in x.values()),default=0.),by_column=x)
def run(out_dir):
    if talib.__version__!="0.7.1":raise ValueError("TA-Lib pin")
    verify(ROOT/"data",52,DATA_DIGEST);verify(ROOT/"results",135,RESULT_DIGEST)
    if subprocess.check_output(["git","-C",str(SRC),"rev-parse","HEAD"],text=True).strip()!=SOURCE:raise ValueError("source")
    if subprocess.check_output(["git","-C",str(SRC),"status","--porcelain","--untracked-files=no","--","research/kalman_daily20"],text=True).strip():raise ValueError("dirty")
    data=ROOT/"data";market=data/"market";features=data/"features"
    symbols=list(dict.fromkeys(CORE+list(CONTEXT)))
    bars={s:load_bars(market_file(market,s)) for s in symbols}
    cal=portfolio.validate_sessions({s:x[["open","close"]] for s,x in bars.items()})
    if len(symbols)!=26 or len(cal)!=727 or str(cal[-1].date())!="2026-11-23":raise ValueError("coverage")
    raw={s:pd.read_parquet(market_file(market,s)).sort_values("timestamp").reset_index(drop=True) for s in CORE}
    rawdates={s:pd.to_datetime(v.timestamp,utc=True).dt.tz_localize(None).dt.normalize() for s,v in raw.items()}
    context_full=context(bars);context_old=train.context_frame(market)
    assemble={};raw_parity={};prefix={};prefix_vs_archive={};warmup={};tail=[]
    full={};arch={}
    for s in CORE:
        a=normalized(pd.read_parquet(feature_file(features,s)))
        f=normalized(build_talib_features(raw[s]))
        prev=train.feature_frame(s,market,features,context_old,20.)
        old=prev[COLS].reindex(cal)
        p=predictors(bars[s],a,context_full).reindex(cal)
        q=predictors(bars[s],f,context_full).reindex(cal)
        compare(p,old,assemble);compare(q,old,raw_parity)
        full[s]=q;arch[s]=old
        # The last four sessions lack historical completed exit labels.
        for t in cal[-4:]:
            tail.append(dict(symbol=s,session=str(t.date()),finite_features=int(q.loc[t].notna().sum()),
                             archived_label_missing=bool(pd.isna(prev.at[t,"net_return"]))))
        # The producer's global >=40-observation warm-up gate can change old prefix values.
        # These early rows are outside the 2024-26 evaluation window.
        for n in (15,20,28,34,39):
            short=normalized(build_talib_features(raw[s].iloc[:n]))
            index=short.index[-1:]
            compare(short.loc[index,list(IND.values())],f.loc[index,list(IND.values())],warmup)
    # Fixed approximately three-week spacing, all year boundary endpoints and final five dates.
    indices=sorted(set(range(0,len(cal),15))|set(range(len(cal)-5,len(cal)))|
        {i for i in range(1,len(cal)) if cal[i].year!=cal[i-1].year}|
        {i-1 for i in range(1,len(cal)) if cal[i].year!=cal[i-1].year})
    for i in indices:
        dt=cal[i];ctx=context({s:x.loc[:dt] for s,x in bars.items()})
        for s in CORE:
            short=raw[s].loc[rawdates[s].le(dt)]
            f=normalized(build_talib_features(short))
            q=predictors(bars[s].loc[:dt],f,ctx).loc[[dt]]
            compare(q,full[s].loc[[dt]],prefix)
            compare(q,arch[s].loc[[dt]],prefix_vs_archive)
        if i%150==0 or i==indices[-1]:print("PREFIX_DATE",str(dt.date()),flush=True)
    checks={"archived_indicator_assembly":totals(assemble),"raw_indicator_rebuild":totals(raw_parity),
        "prefix_vs_raw_full":totals(prefix),"prefix_vs_archive":totals(prefix_vs_archive),
        "early_warmup_diagnostic":totals(warmup)}
    r=dict(schema="kalman-frozen-prefix-audit-v1",scope="previously_inspected_adjusted_history_only",
        research_only=True,source_finality_certified=False,new_holdout=False,capture_authorized=False,
        production_writes=False,live_changes=False,source_sha=SOURCE,talib_version=talib.__version__,
        frozen_members=187,symbols=len(CORE),sessions=len(cal),predictors=len(COLS),cutoffs=len(indices),
        cutoff_dates=[str(cal[i].date()) for i in indices],atol=ATOL,rtol=RTOL,checks=checks,
        last_four=dict(rows=len(tail),missing_labels=sum(v["archived_label_missing"] for v in tail),
            fully_finite_feature_rows=sum(v["finite_features"]==len(COLS) for v in tail),
            missing_features=sum(len(COLS)-v["finite_features"] for v in tail)),
        limits=["Adjusted snapshot prefix invariance is not point-in-time source vintage authenticity.",
          "Selected cutoff dates test feature computation only, not model training, eligibility, order, or prospective signal generation.",
          "TA-Lib early global warmup differs before 40 observations; historical evaluation starts much later.",
          "Local library version pinned, binary provenance not equivalent to archived original platform."])
    path=Path(out_dir)/"prefix-audit.json";path.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("PREFIX_AUDIT_COMPLETE",hashlib.sha256(path.read_bytes()).hexdigest(),flush=True)
    print(json.dumps({**{k:v for k,v in r.items() if k not in ("checks","cutoff_dates","limits")},
        "checks":{k:{x:y for x,y in v.items() if x!="by_column"} for k,v in checks.items()}},separators=(",",":")),flush=True)
    for k,v in checks.items():
        if v["tolerance_fail"]:print("DIFFERENCES",k,json.dumps({c:z for c,z in v["by_column"].items() if z["tolerance_fail"]}),flush=True)
    return r
