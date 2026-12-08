"""Retrospective factor exposure and empirical monthly risk diagnostics."""
import argparse,hashlib,io,json,pathlib,re,zipfile
import numpy as np
import pandas as pd
import requests
from optimizer import SOURCES,POLICY,dump,sha
PINS={
"b02":SOURCES["b02"],"b06":SOURCES["b06"],
"qqq-20":("e3dc2e45b576e7bcd3dc948e1316275cc6233771e293d6770b6dd6ab3b791d26","b1fde1d30108a670ef603021cb6b47d94bfad849c1c46e3dc6c831a0b60f0a57",477),
"qqq-40":("d4b9142da5ea2536088349c18ebc7f9c06813e76d4d727d3f7f27f1f65a598a0","209a8d13ef83ba4c8f832dbd7bd3a4e639f69d3d82ff2566c091cd5b99e3626e",477),
"qqq-80":("dbde48ee2ddb71248c035207442d8a92f0ae272c2f00f5b84122eb10eda3392d","1628722ac10d01a98530d9f00ded9787c5ede9871b3762cdee6c69737445c78e",477),
"spy-20":("a4232fc0718628054e91374028be14a833d53b53a321ec48d4ed1b00863e1f34","66166bbd6d51f0b88cf941d0180e19f39751dcb1b2e57dde305a7fceeb8bd7ed",477),
"spy-40":("6ce186dc3b7e71d4f789cec82e31c19f38fe6337d6539e0442322727310836fa","c750c8fcf60e258baba0b9066492539c5f995af5cf11478e1b5901b0bab80e76",477),
"spy-80":("0ed8af086ab40eafa372878fe7d126770c0d371521fd573490e80b13cc2f7381","b41ad06a963a5ebff677eee1c4ff641f133275b44248cf2d003492b748aba1ae",477)}
FILES={"ff5":("F-F_Research_Data_5_Factors_2x3_CSV.zip",["mkt","smb","hml","rmw","cma","rf"]),"mom":("F-F_Momentum_Factor_CSV.zip",["mom"])}
SPECS={"market":["mkt"],"size_value":["mkt","smb","hml"],"six_factor":["mkt","smb","hml","rmw","cma","mom"]}
WINDOWS={"2018q4":("2018-10","2018-12"),"2020q1q2":("2020-02","2020-04"),"2022":("2022-01","2022-12"),"2025spring":("2025-02","2025-04")}
SCENARIOS={"market_down":(-.10,0,0,0,0,0),"growth_rotation":(-.05,-.03,.06,0,0,-.04),"momentum_reversal":(-.03,0,0,0,0,-.10),"multi_factor":(-.10,-.05,-.05,-.03,-.03,-.06)}
def parse(blob,cols):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name=next(n for n in z.namelist() if n.lower().endswith(".csv"))
        if z.getinfo(name).file_size>10_000_000:raise ValueError("ZIP_SIZE")
        text=z.read(name).decode("latin-1")
    lines=[x for x in text.splitlines() if re.match(r"^\s*\d{6}\s*,",x)]
    a=pd.read_csv(io.StringIO("\n".join(lines)),header=None,names=["date"]+cols)
    a["month"]=pd.to_datetime(a.pop("date").astype(str),format="%Y%m").dt.to_period("M").astype(str)
    a=a[a.month.between("2017-01","2026-11")].copy()
    if a.empty or a.month.duplicated().any() or not np.isfinite(a[cols]).all().all() or (a[cols].abs()>=90).any().any():raise ValueError("FACTOR_FORMAT")
    a[cols]/=100.
    return a.set_index("month").sort_index()
def collect(out):
    out.mkdir(parents=True,exist_ok=True);rows=[];parts=[]
    for key,(file,cols) in FILES.items():
        url="https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"+file
        try:
            r=requests.get(url,timeout=35,headers={"User-Agent":"KALMAN public research data validation"});r.raise_for_status()
            a=parse(r.content,cols);parts.append(a)
            rows.append({"source":key,"url":url,"state":"FORMAT_PASS","months":len(a),"first":a.index[0],"last":a.index[-1],"response_sha256":hashlib.sha256(r.content).hexdigest()})
        except Exception as e:rows.append({"source":key,"url":url,"state":"HOLD","reason":type(e).__name__})
    q=pd.concat(parts,axis=1,join="inner") if len(parts)==2 else pd.DataFrame()
    ready=len(q)>=100 and q.index.tolist()==pd.period_range(q.index[0],q.index[-1],freq="M").astype(str).tolist() and q.index[0]=="2017-01"
    receipt={**POLICY,"sources":rows,"ready":bool(ready),"months":len(q),"vintage_certified":False,"used_as_forecast_input":False}
    if ready:
        q.to_csv(out/"factors.csv",float_format="%.12g")
        receipt.update(first=q.index[0],last=q.index[-1],factor_sha256=sha(out/"factors.csv"))
    dump(out/"factor_receipt.json",receipt)
    print("FACTORS",bool(ready),len(q),flush=True)
def tail(x,p=.10):
    # Discrete empirical expected shortfall with fractional mass at quantile boundary.
    a=np.sort(np.asarray(x,float));n=len(a)*p;k=int(n)
    return float((a[:k].sum()+(n-k)*a[k])/n)
def risk(x,b):
    nav=np.r_[1.,np.cumprod(1+x)];sd=x.std(ddof=1)
    corr=float(np.corrcoef(x,b)[0,1]) if sd>1e-12 and b.std(ddof=1)>1e-12 else None
    return {"months":len(x),"return":float(nav[-1]-1),"annualized_monthly_vol":float(sd*np.sqrt(12)),"monthly_mdd":float((nav/np.maximum.accumulate(nav)-1).min()),"worst_month":float(x.min()),"es05_return":tail(x,.05),"es10_return":tail(x,.10),"negative_months":int((x<0).sum()),"matched_correlation":corr,"matched_return":float(np.prod(1+b)-1)}
def regression(y,f,cols):
    X=np.c_[np.ones(len(f)),f[cols].to_numpy(float)];Y=y-f.rf.to_numpy()[:,None]
    if len(f)<36 or np.linalg.matrix_rank(X)!=X.shape[1]:raise ValueError("REGRESSION_SUPPORT")
    co=np.linalg.lstsq(X,Y,rcond=None)[0];res=Y-X@co
    ss=((Y-Y.mean(axis=0))**2).sum(axis=0)
    r2=1-np.divide((res**2).sum(axis=0),ss,out=np.full(Y.shape[1],np.nan),where=ss>1e-16)
    # Newey-West intercept standard error, fixed lag three, no p-values.
    u=res*((X@np.linalg.inv(X.T@X))[:,0])[:,None]
    v=(u*u).sum(axis=0)
    for lag in range(1,4):v+=2*(1-lag/4)*(u[lag:]*u[:-lag]).sum(axis=0)
    return co,res,r2,np.sqrt(np.maximum(v,0.))
def run(inp,factors,out,tag):
    out.mkdir(parents=True,exist_ok=True)
    hs,hm,n=PINS[tag]
    if sha(inp/"summary.csv")!=hs or sha(inp/"monthly.csv")!=hm:raise ValueError("PINNED_PATH_HOLD")
    s=pd.read_csv(inp/"summary.csv");m=pd.read_csv(inp/"monthly.csv")
    assert len(s)==n and s.id.is_unique
    m=m[m.month<"2026-12"].copy()
    assert set(m.id)==set(s.id) and not m.duplicated(["id","month"]).any()
    if tag in ("b02","b06"):m["matched"]=m.matched_spy
    assert np.isfinite(m[["return","matched"]]).all().all() and (m[["return","matched"]]>-1).all().all()
    fr=json.loads((factors/"factor_receipt.json").read_text())
    ff=None
    if fr["ready"]:
        assert sha(factors/"factors.csv")==fr["factor_sha256"]
        ff=pd.read_csv(factors/"factors.csv",index_col="month")
    risks=[];hist=[];fits=[];shock=[]
    for ident,g in m.groupby("id"):
        g=g.sort_values("month")
        assert len(g)==(119 if tag in ("b02","b06") else (59 if "__nested" in ident else 83))
        key={"id":tag+":"+ident,"source":tag,"scientific_status":"HOLD"}
        risks.append({**key,**risk(g["return"].to_numpy(),g.matched.to_numpy())})
        for window,(lo,hi) in WINDOWS.items():
            z=g[g.month.between(lo,hi)];expected=len(pd.period_range(lo,hi,freq="M"))
            good=len(z)==expected
            hist.append({**key,"window":window,"months":len(z),"state":"COMPLETE" if good else "NO_FULL_SUPPORT",
                         "return":float(np.prod(1+z["return"])-1) if good else None,
                         "matched_return":float(np.prod(1+z.matched)-1) if good else None})
    if ff is not None:
        # Group equal date supports for vectorized factor regression.
        for length,g in m.groupby(m.groupby("id").id.transform("size")):
            p=g.pivot(index="month",columns="id",values="return").sort_index()
            assert np.isfinite(p.to_numpy()).all()
            for window,lo in [("native","2017-01"),("common","2022-01")]:
                dates=p.index.intersection(ff.index);dates=dates[dates>=lo]
                f=ff.loc[dates];y=p.loc[dates].to_numpy()
                for spec,cols in SPECS.items():
                    co,res,r2,se=regression(y,f,cols)
                    for j,ident in enumerate(p.columns):
                        key={"id":tag+":"+ident,"source":tag,"window":window,"spec":spec,"scientific_status":"HOLD"}
                        row={**key,"months":len(f),"first":dates[0],"last":dates[-1],"monthly_intercept":float(co[0,j]),"hac3_intercept_se":float(se[j]),"r2":float(r2[j]) if np.isfinite(r2[j]) else None,"annualized_residual_vol":float(res[:,j].std(ddof=XDF(cols))*np.sqrt(12))}
                        row.update({c:float(co[i+1,j]) for i,c in enumerate(cols)})
                        fits.append(row)
                        if spec=="six_factor" and window=="native":
                            for scenario,v in SCENARIOS.items():
                                shock.append({"id":key["id"],"source":tag,"scenario":scenario,"linear_factor_component":float(co[1:,j]@v),"scientific_status":"HOLD"})
    for name,rows,columns in [("risk",risks,None),("historical",hist,None),("factors",fits,["id","source","window","spec"] if not fits else None),("shocks",shock,["id","source","scenario"] if not shock else None)]:
        pd.DataFrame(rows,columns=columns).to_csv(out/(name+".csv"),index=False,float_format="%.12g")
    assert len(risks)==n and len(hist)==4*n and len(fits)==(6*n if ff is not None else 0) and len(shock)==(4*n if ff is not None else 0)
    dump(out/"attribution_receipt.json",{**POLICY,"source":tag,"paths":n,"risk_rows":len(risks),"historical_cells":len(hist),"factor_cells":len(fits),"shock_cells":len(shock),"factor_ready":fr["ready"],"factor_receipt_sha256":sha(factors/"factor_receipt.json"),"input_summary_sha256":hs,"input_monthly_sha256":hm})
    print("ATTRIBUTION",tag,n,len(fits),len(shock),flush=True)
def XDF(cols):return len(cols)+1
if __name__=="__main__":
    p=argparse.ArgumentParser();s=p.add_subparsers(dest="cmd",required=True)
    a=s.add_parser("collect");a.add_argument("--out",type=pathlib.Path,required=True)
    a=s.add_parser("run");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--factors",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,required=True);a.add_argument("--tag",choices=PINS,required=True)
    z=p.parse_args()
    if z.cmd=="collect":collect(z.out)
    else:run(z.input,z.factors,z.out,z.tag)
