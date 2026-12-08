"""Monthly ledger reconciliation, nested chronology and joint stress."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from allocation import SOURCES,MONTHS,BENCH,COHORTS,COSTS,OVERLAY,POLICIES,NESTED,START,NEST_START,BASE,POLICY,dump,sha,policy_name,choose
from cross_batch import joint,BLOCKS,BOOT_DRAWS
PRIOR_HASH="5797a506a8eb36b2df1ef08f2e46d5b83b984ff523366b87780484df7d3b433a"
def expected(bench,cost):
    ids={}
    for co in COHORTS:
        for fee in OVERLAY:
            pre=f"{bench}_c{cost}_{co}_f{fee}"
            for kind,names in [("dynamic",[policy_name(p) for p in POLICIES]),("static_equal",["equal"]),
                               ("static_hold",["hold"]),("nested",NESTED),("nested_static",["equal"])]:
                for name in names:ids[pre+"__"+kind+"__"+name]=(pre,kind,name)
    return ids

def check(path,bench,cost):
    s=pd.read_csv(path/"summary.csv");m=pd.read_csv(path/"monthly.csv");a=pd.read_csv(path/"nested_choices.csv")
    r=json.loads((path/"allocation_receipt.json").read_text())
    ids=expected(bench,cost)
    assert len(s)==477 and s.id.is_unique and set(s.id)==set(ids)
    assert s.set_index("id")[["prefix","kind","policy"]].apply(tuple,axis=1).to_dict()==ids
    assert len(m)==38943 and set(m.id)==set(ids) and not m.duplicated(["id","month"]).any()
    ix=s.set_index("id").sort_index()
    dates=MONTHS[START:].astype(str).tolist();nd=dates[NEST_START:]
    assert len(dates)==83 and len(nd)==59
    assert np.isfinite(s.select_dtypes(include="number")).all().all()
    assert np.isfinite(m.select_dtypes(include="number")).all().all()
    assert (s.min_cash>=-1e-7).all() and s.mean_cash_fraction.between(0,1).all()
    assert m.cash_fraction.between(0,1).all() and (m.nav>0).all() and (m.fee>=0).all()
    assert m.turnover.between(0,2+1e-9).all() and (s.scientific_status=="HOLD").all()
    assert set(s.rank_benchmark)=={bench} and set(s.underlying_cost_bp)=={cost}
    assert s.groupby("cohort").sleeves.unique().map(list).to_dict()=={"b02":[672],"b06":[1152],"combined":[1824]}
    for ident,v in m.groupby("id"):
        v=v.sort_values("month");row=ix.loc[ident]
        assert v.month.tolist()==(nd if row.kind.startswith("nested") else dates)
        nav=v.nav.to_numpy();prev=np.r_[BASE,nav[:-1]]
        np.testing.assert_allclose(nav/prev-1,v["return"],rtol=1e-7,atol=1e-10)
        np.testing.assert_allclose(v.fee,v.turnover*prev*row.switch_fee_bp/10000,rtol=1e-8,atol=1e-8)
        assert np.isclose(nav[-1]/BASE-1,row["return"],rtol=1e-8,atol=1e-9)
        assert np.isclose(np.prod(1+v["return"])-1,row["return"],rtol=1e-8,atol=1e-9)
        assert np.isclose(np.prod(1+v.matched)-1,row.matched_return,rtol=1e-8,atol=1e-9)
        assert np.isclose(v.fee.sum(),row.fee_total,rtol=1e-8,atol=1e-8)
        assert np.isclose(v.turnover.sum(),row.turnover_sum,rtol=1e-8,atol=1e-8)
        if row.kind=="static_hold":assert (v.iloc[1:].fee==0).all() and (v.iloc[1:].turnover==0).all()
    assert len(a)==90 and not a.duplicated(["prefix","method","test_year"]).any()
    assert set(a.test_year)==set(range(2022,2027)) and (a.train_last<a.test_first).all()
    # Independently reconstruct annual nested policy choice from prior shadow ledger.
    for pre,g in a.groupby("prefix"):
        assert len(g)==10 and set(g.method)==set(NESTED)
        names=[pre+"__dynamic__"+policy_name(p) for p in POLICIES]
        z=m[m.id.isin(names+[pre+"__static_equal__equal"])].pivot(index="month",columns="id",values="return")
        x=z[names].to_numpy()-z[[pre+"__static_equal__equal"]].to_numpy()
        for row in g.itertuples():
            t=dates.index(row.test_first)
            assert row.train_first==dates[t-24] and row.train_last==dates[t-1]
            choice=int(choose(x[t-24:t],row.method,1)[0])
            # CSV round-off can change numerically tied scores; verify score-equivalence if different.
            if choice!=row.chosen_policy_index:
                tr=x[t-24:t];v=tr.mean(axis=0)
                if row.method=="risk_scaled":
                    sd=tr.std(axis=0,ddof=1);v=np.divide(v,sd,out=np.full_like(v,-np.inf),where=sd>1e-12)
                assert np.isclose(v[choice],v[row.chosen_policy_index],rtol=1e-8,atol=1e-10)
            assert row.chosen_policy==policy_name(POLICIES[row.chosen_policy_index])
    assert r["counts"]=={"summary":len(s),"monthly":len(m),"nested_choices":len(a)}
    assert r["sources"]=={k:list(v) for k,v in SOURCES.items()} and r["actual_security_switches_verified"]==0
    return s,m,a

def compare(s,m,kind):
    d=s[s.kind==kind].sort_values("id");ids=d.id.tolist()
    x=m[m.id.isin(ids)].pivot(index="month",columns="id",values="return").reindex(columns=ids)
    base=d.prefix+"__"+("static_equal" if kind=="dynamic" else "nested_static")+"__equal"
    y=m[m.id.isin(base)].pivot(index="month",columns="id",values="return").reindex(index=x.index,columns=base.tolist())
    v=x.to_numpy()-y.to_numpy()
    assert np.isfinite(v).all() and v.shape==(83 if kind=="dynamic" else 59,len(ids))
    return v,ids

def stress(inp,out,bench,block,smoke=False):
    out.mkdir(parents=True,exist_ok=True)
    frames=[];hashes={}
    costs=(40,) if smoke else COSTS
    for cost in costs:
        p=inp/f"dynamic-allocation-{bench}-{cost}"
        s,m,a=check(p,bench,cost);frames.append((s,m))
        hashes[str(cost)]={"summary":sha(p/"summary.csv"),"monthly":sha(p/"monthly.csv")}
    rows=[]
    for kind,n in [("dynamic",432),("nested",18)]:
        parts=[compare(s,m,kind) for s,m in frames]
        x=np.concatenate([v for v,ids in parts],axis=1);ids=sum([ids for v,ids in parts],[])
        assert len(ids)==n*len(costs) and len(set(ids))==len(ids)
        obs,se,t,raw,adj,valid=joint(x,block)
        rows.append(pd.DataFrame({"id":ids,"kind":kind,"rank_benchmark":bench,"block_months":block,
            "mean_monthly_delta_static":obs,"bootstrap_se":se,"studentized":np.where(valid,t,np.nan),
            "p_unadjusted":raw,"p_max_adjusted":adj,"evaluable":valid,"scientific_status":"HOLD"}))
    z=pd.concat(rows,ignore_index=True);z.to_csv(out/"stress.csv",index=False,float_format="%.12g")
    dump(out/"stress_receipt.json",{**POLICY,"benchmark":bench,"block_months":block,"rows":len(z),"draws":BOOT_DRAWS,"inputs":hashes,
        "adjusted_005":int(z.p_max_adjusted.lt(.05).sum()),"comparison":"same-cohort same-overlay-fee static monthly equal rebalance; separate dynamic and nested families"})
    print("DYNAMIC_STRESS",bench,block,len(z),int(z.p_max_adjusted.lt(.05).sum()),flush=True)

def aggregate(inp,stress_dir,prior,out):
    out.mkdir(parents=True,exist_ok=True)
    assert sha(prior)==PRIOR_HASH
    old=json.loads(prior.read_text());assert old["scientific_acceptance"]=="HOLD" and old["joint_cells"]==32832
    summaries=[];audits=[];paths={};tests=[]
    for b in BENCH:
        for cost in COSTS:
            p=inp/f"dynamic-allocation-{b}-{cost}";s,m,a=check(p,b,cost)
            summaries.append(s);audits.append(a)
            paths[b,str(cost)]={"summary":sha(p/"summary.csv"),"monthly":sha(p/"monthly.csv")}
        for block in BLOCKS:
            p=stress_dir/f"dynamic-stress-{b}-{block}"
            r=json.loads((p/"stress_receipt.json").read_text());x=pd.read_csv(p/"stress.csv")
            assert r["inputs"]=={str(c):paths[b,str(c)] for c in COSTS} and r["draws"]==BOOT_DRAWS
            assert len(x)==1350 and x.id.is_unique and set(x.rank_benchmark)=={b} and set(x.block_months)=={block}
            ids={i for c in COSTS for i,(_,kind,_) in expected(b,c).items() if kind in ("dynamic","nested")}
            assert set(x.id)==ids and x.groupby("kind").size().to_dict()=={"dynamic":1296,"nested":54}
            v=x.evaluable
            assert x.loc[v,"p_max_adjusted"].between(0,1).all() and x.loc[v,"p_unadjusted"].between(0,1).all()
            assert (x.loc[v,"p_max_adjusted"]>=x.loc[v,"p_unadjusted"]-1e-10).all() and x.loc[~v,"p_max_adjusted"].isna().all()
            tests.append(x)
    s=pd.concat(summaries,ignore_index=True);a=pd.concat(audits,ignore_index=True);q=pd.concat(tests,ignore_index=True)
    assert len(s)==2862 and s.id.is_unique and len(a)==540 and len(q)==8100 and not q.duplicated(["id","block_months"]).any()
    assert q.groupby("id").size().eq(3).all()
    ix=s.set_index("id")["return"]
    s["static_reference"]=[ix[pre+"__"+base+"__equal"] for pre,base in zip(s.prefix,s.baseline_kind)]
    s["delta_static"]=s["return"]-s.static_reference
    s["delta_matched"]=s["return"]-s.matched_return
    robust=q.assign(ok=q.evaluable&q.p_max_adjusted.lt(.05)).groupby("id").ok.all()
    s["all_three_adjusted_005"]=s.id.map(robust).eq(True)
    v=s[s.kind.isin(["dynamic","nested"])].copy()
    s.to_csv(out/"summary.csv",index=False);a.to_csv(out/"nested_choices.csv",index=False);q.to_csv(out/"joint_stress.csv",index=False)
    v.groupby(["kind","switch_fee_bp"]).agg(cases=("id","size"),median_return=("return","median"),median_mdd=("monthly_mdd","median"),median_delta_static=("delta_static","median"),median_cash=("mean_cash_fraction","median"),positive_delta=("delta_static",lambda x:int((x>0).sum()))).reset_index().to_csv(out/"fee_summary.csv",index=False)
    dump(out/"final_receipt.json",{**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","portfolio_cases":len(s),"dynamic_cases":int(s.kind.eq("dynamic").sum()),"nested_cases":int(s.kind.eq("nested").sum()),"static_controls":int((~s.kind.isin(["dynamic","nested"])).sum()),"monthly_rows":233658,"nested_choice_rows":len(a),"joint_cells":len(q),"dynamic_positive_static":int(((s.kind=="dynamic")&(s.delta_static>0)).sum()),"nested_positive_static":int(((s.kind=="nested")&(s.delta_static>0)).sum()),"robust_all_three_adjusted":int(robust.sum()),"actual_security_switches_verified":0,"prior_receipt_sha256":sha(prior),"source_snapshots_differ":True,"prospective_evidence_verified":0,"scientific_acceptance":"HOLD"})
    print("DYNAMIC_VALIDATED",len(s),len(q),int(robust.sum()),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("check");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--benchmark",choices=BENCH,required=True);a.add_argument("--cost",type=int,choices=COSTS,required=True)
    a=sub.add_parser("stress");a.add_argument("--input",type=pathlib.Path,required=True);a.add_argument("--out",type=pathlib.Path,required=True);a.add_argument("--benchmark",choices=BENCH,required=True);a.add_argument("--block",type=int,choices=BLOCKS,required=True);a.add_argument("--smoke",action="store_true")
    a=sub.add_parser("aggregate")
    for x in ("input","stress","prior","out"):a.add_argument("--"+x,type=pathlib.Path,required=True)
    z=p.parse_args()
    if z.cmd=="check":print("ALLOCATION_GRID_PASS",len(check(z.input,z.benchmark,z.cost)[0]),flush=True)
    elif z.cmd=="stress":stress(z.input,z.out,z.benchmark,z.block,z.smoke)
    else:aggregate(z.input,z.stress,z.prior,z.out)
