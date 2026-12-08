"""Exact grid, causal risk guard, cost ledger and attribution validation."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from optimizer import CONFIG,COHORTS,OVERLAY,BENCH,COSTS,MONTHS,START,BASE,SOURCES,POLICY,sha,dump,name,CAP
from attribution import PINS,SPECS,WINDOWS,SCENARIOS
PRIOR_HASH="c61a46e17ce391e54cbcdff00375e0113f414b03fb31ecfa87570378fef27f64"
def check_opt(path,b,c):
    s=pd.read_csv(path/"summary.csv");m=pd.read_csv(path/"monthly.csv")
    r=json.loads((path/"optimizer_receipt.json").read_text())
    ids={f"{b}_c{c}_{co}_f{f}__risk__{name(p)}" for co in COHORTS for f in OVERLAY for p in CONFIG}
    assert len(s)==144 and s.id.is_unique and set(s.id)==ids
    assert len(m)==11952 and set(m.id)==ids and not m.duplicated(["id","month"]).any()
    assert set(s.rank_benchmark)=={b} and set(s.underlying_cost_bp)=={c}
    assert np.isfinite(s.select_dtypes(include="number")).all().all() and np.isfinite(m.select_dtypes(include="number")).all().all()
    assert (s.min_cash>=-1e-7).all() and m.cash_fraction.between(-1e-9,1+1e-9).all()
    assert (m.nav>0).all() and m.turnover.between(0,2+1e-9).all() and (m.fee>=0).all()
    assert m.hhi.between(.05-1e-9,CAP+1e-9).all()
    np.testing.assert_allclose(m.effective_sleeves,1/m.hhi,rtol=1e-9)
    np.testing.assert_allclose(m.target_exposure,1-.5*m.guard_active,atol=1e-10)
    np.testing.assert_allclose(m.cash_fraction,1-m.target_exposure,atol=1e-9)
    ix=s.set_index("id");dates=MONTHS[START:].astype(str).tolist()
    for ident,v in m.groupby("id"):
        row=ix.loc[ident];v=v.sort_values("month")
        assert v.month.tolist()==dates
        nav=v.nav.to_numpy();prev=np.r_[BASE,nav[:-1]];peak=np.maximum.accumulate(prev)
        dd=prev/peak-1
        np.testing.assert_allclose(v.prior_drawdown,dd,atol=1e-9)
        np.testing.assert_allclose(nav/prev-1,v["return"],atol=1e-9,rtol=1e-8)
        np.testing.assert_allclose(v.fee,v.turnover*prev*row.switch_fee_bp/10000,rtol=1e-8,atol=1e-8)
        assert np.isclose(row["return"],nav[-1]/BASE-1,atol=1e-9,rtol=1e-8)
        assert np.isclose(row.monthly_mdd,(np.r_[BASE,nav]/np.maximum.accumulate(np.r_[BASE,nav])-1).min(),atol=1e-9)
        assert np.isclose(row.matched_return,np.prod(1+v.matched)-1,atol=1e-9,rtol=1e-8)
        assert np.isclose(row.fee_total,v.fee.sum(),atol=1e-8,rtol=1e-8)
        assert row.guard_months==v.guard_active.sum()
        active=False
        for d,g in zip(dd,v.guard_active):
            active=row.guard!="none" and (d<=-.15 or (active and d<-.075))
            # Tolerance only for roundoff at an exact boundary.
            assert bool(g)==active or min(abs(d+.15),abs(d+.075))<1e-9
    assert r["sources"]=={k:list(v) for k,v in SOURCES.items()} and r["cases"]==144 and r["monthly_rows"]==11952 and r["actual_security_switches_verified"]==0
    assert (s.scientific_status=="HOLD").all()
    return s,m
def check_attr(path,tag,factor):
    r=json.loads((path/"attribution_receipt.json").read_text())
    n=PINS[tag][2]
    a=pd.read_csv(path/"risk.csv");h=pd.read_csv(path/"historical.csv");f=pd.read_csv(path/"factors.csv");q=pd.read_csv(path/"shocks.csv")
    assert len(a)==n and a.id.is_unique and len(h)==4*n and not h.duplicated(["id","window"]).any()
    assert set(a.id)==set(h.id) and set(h.window)==set(WINDOWS)
    assert (a.es05_return<=a.es10_return+1e-10).all() and (a.worst_month<=a.es05_return+1e-10).all()
    assert a.monthly_mdd.le(1e-10).all()
    assert h.loc[h.state!="COMPLETE","return"].isna().all()
    assert r["factor_receipt_sha256"]==sha(factor/"factor_receipt.json")
    assert r["input_summary_sha256"]==PINS[tag][0] and r["input_monthly_sha256"]==PINS[tag][1]
    fr=json.loads((factor/"factor_receipt.json").read_text())
    assert len(f)==(6*n if fr["ready"] else 0) and len(q)==(4*n if fr["ready"] else 0)
    assert r["factor_cells"]==len(f) and r["shock_cells"]==len(q)
    if fr["ready"]:
        assert set(a.id)==set(f.id)==set(q.id)
        assert not f.duplicated(["id","window","spec"]).any() and set(f.spec)==set(SPECS) and set(f.window)=={"native","common"}
        assert not q.duplicated(["id","scenario"]).any() and set(q.scenario)==set(SCENARIOS)
        assert f.months.ge(36).all() and (f["last"]<=fr["last"]).all()
        assert f.annualized_residual_vol.ge(0).all() and f.hac3_intercept_se.ge(0).all() and f.r2.dropna().le(1+1e-9).all()
        co=f[(f.window=="native")&(f.spec=="six_factor")].set_index("id")
        for k,v in SCENARIOS.items():
            x=q[q.scenario==k].set_index("id").sort_index()
            np.testing.assert_allclose(x.linear_factor_component,co.loc[x.index,SPECS["six_factor"]].to_numpy()@v,rtol=1e-8,atol=1e-10)
    return a,h,f,q
def aggregate(optim,attrib,factor,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    assert sha(prior)==PRIOR_HASH
    p=json.loads(prior.read_text());assert p["scientific_acceptance"]=="HOLD" and p["portfolio_cases"]==2862
    opts=[];attr=[[],[],[],[]]
    for b in BENCH:
        for c in COSTS:opts.append(check_opt(optim/f"risk-opt-{b}-{c}",b,c)[0])
    s=pd.concat(opts,ignore_index=True);assert len(s)==864 and s.id.is_unique
    equal=s[(s.method=="equal")&(s.guard=="none")].set_index(["prefix","lookback"])
    s["reference_return"]=[equal.loc[(p,l),"return"] for p,l in zip(s.prefix,s.lookback)]
    s["reference_mdd"]=[equal.loc[(p,l),"monthly_mdd"] for p,l in zip(s.prefix,s.lookback)]
    s["delta_return"]=s["return"]-s.reference_return;s["delta_mdd"]=s.monthly_mdd-s.reference_mdd
    for tag in PINS:
        for i,v in enumerate(check_attr(attrib/f"risk-attribution-{tag}",tag,factor)):attr[i].append(v)
    a,h,f,q=[pd.concat(v,ignore_index=True) for v in attr]
    n=sum(v[2] for v in PINS.values());assert n==8334 and len(a)==n and len(h)==33336
    fr=json.loads((factor/"factor_receipt.json").read_text())
    assert len(f)==(50004 if fr["ready"] else 0) and len(q)==(33336 if fr["ready"] else 0)
    s.to_csv(out/"optimizer_summary.csv",index=False)
    s.groupby(["method","guard","switch_fee_bp"]).agg(cases=("id","size"),median_return=("return","median"),median_mdd=("monthly_mdd","median"),median_delta_return=("delta_return","median"),median_delta_mdd=("delta_mdd","median"),median_effective_sleeves=("mean_effective_sleeves","median")).reset_index().to_csv(out/"optimizer_methods.csv",index=False)
    for name,v in [("risk",a),("historical",h),("factors",f),("shocks",q)]:v.to_csv(out/(name+".csv"),index=False)
    dump(out/"final_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","optimizer_cases":len(s),"optimizer_monthly_rows":71712,"risk_paths":len(a),"historical_cells":len(h),"historical_full_support":int(h.state.eq("COMPLETE").sum()),"factor_cells":len(f),"shock_cells":len(q),"factor_months":fr["months"],"factor_last":fr.get("last"),"factor_ready":fr["ready"],"improved_mdd_cases":int(s.delta_mdd.gt(1e-10).sum()),"both_return_and_mdd_improved":int((s.delta_mdd.gt(1e-10)&s.delta_return.gt(1e-10)).sum()),"actual_security_switches_verified":0,"prospective_evidence_verified":0,"prior_receipt_sha256":sha(prior)})
    print("RISK_VALIDATED",len(s),len(a),len(f),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("check")
    for k in ("opt","attrib","factor"):a.add_argument("--"+k,type=pathlib.Path,required=True)
    a=sub.add_parser("aggregate")
    for k in ("optim","attrib","factor","prior","out"):a.add_argument("--"+k,type=pathlib.Path,required=True)
    z=p.parse_args()
    if z.cmd=="check":
        s,m=check_opt(z.opt,"spy",40);a,h,f,q=check_attr(z.attrib,"spy-40",z.factor);print("RISK_GRID_PASS",len(s),len(a),len(f),flush=True)
    else:aggregate(z.optim,z.attrib,z.factor,z.prior,z.out)
