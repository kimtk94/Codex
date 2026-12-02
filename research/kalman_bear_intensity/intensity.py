"""Frozen candidate breadth and exposure study; no new signal or live data."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"kalman_bear_timing"))
import replay as timing

MODES=("MARKET_DATE","SIGNAL_DATE","BREADTH_GE2","BREADTH_GE3","VIX1_FALL",
       "VIX5_FALL","SMH_LEAD","SMH_LAG","COUNT_WEIGHTED","SIGNAL_LOTS")
PRIOR_SHA="3780d664287f560251a36754411b7af0f5176823b77910bcdcffa6275b8eb4f9"


def input_masks(count,prices,days):
    # New features explicitly aligned to the SPY calendar before lagging.
    # The frozen original Bear admission itself is unchanged.
    cal=prices["SPY"].index
    vix=prices["^VIX"].close.reindex(cal)
    v1=vix.diff().shift(1).reindex(days)
    v5=vix.diff(5).shift(1).reindex(days)
    rel=(prices["SMH"].close/prices["SPY"].close).pct_change(10,fill_method=None).shift(1).reindex(days)
    yes=count.gt(0)
    masks={"MARKET_DATE":count.ge(0),"SIGNAL_DATE":yes,"BREADTH_GE2":count.ge(2),
           "BREADTH_GE3":count.ge(3),"VIX1_FALL":yes&v1.lt(0),"VIX5_FALL":yes&v5.lt(0),
           "SMH_LEAD":yes&rel.gt(0),"SMH_LAG":yes&rel.le(0),"COUNT_WEIGHTED":yes,"SIGNAL_LOTS":yes}
    return masks,v1,v5,rel


def expand_count_lots(rows,count):
    return [{**r,"symbol":r["symbol"]+"_"+str(j)}
            for r in rows for j in range(min(3,int(count.loc[r["signal_date"]])))]


def profiles(count,masks,prices,sessions,days):
    ix={d:i for i,d in enumerate(sessions)}
    groups={"ZERO":count.eq(0),"ONE":count.eq(1),"TWO":count.eq(2),"THREE_PLUS":count.ge(3),**masks}
    out={}
    for etf in timing.ETFS:
        gross=pd.Series([prices[etf].at[sessions[ix[d]+4],"close"]/
                         prices[etf].at[sessions[ix[d]+1],"open"]-1 for d in days],index=days)
        net=(1+gross)*(1-.001)/(1+.001)-1
        out[etf]={}
        for name,mask in groups.items():
            v=net[mask]
            out[etf][name]={"n":len(v),"mean":float(v.mean()) if len(v) else None,
                            "median":float(v.median()) if len(v) else None,
                            "wins":int(v.gt(0).sum()),"severe":int(v.le(-.05).sum())}
    return out


def run(prices,payload,portfolio,prior):
    if (prior["schema"]!="kalman-bear-timing-v1" or prior["source_run_id"]!=timing.RUN_ID
            or prior["new_holdout"] or prior["source_finality_certified"] or prior["approved_live"]):
        raise ValueError("PRIOR_SCOPE")
    ref={(r["cohort"],r["cap"],r["cost_bp"],r["arm"]):r for r in prior["scenarios"]}
    if len(ref)!=120:
        raise ValueError("PRIOR_COVERAGE")
    sessions=portfolio.validate_sessions(prices)
    frame,event_map=timing.candidates(payload,prices,portfolio)
    frame=frame.loc[frame.family.eq("BEAR_LOGISTIC")]
    days=timing.market_days(prices,sessions,portfolio)
    if (len(sessions),len(frame),frame.signal_date.nunique(),len(days))!=(727,89,35,49):
        raise ValueError("FROZEN_COVERAGE")
    if not set(frame.signal_date).issubset(days):
        raise ValueError("SIGNAL_OUTSIDE_MARKET_GATE")
    state=portfolio.market_state(prices)
    rows=[]; profile={}; stress=[]; audits=0; max_error=0.
    for cohort,excluded in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",timing.HIGH_RISK)):
        g=frame.loc[~frame.symbol.isin(excluded)]
        count=g.groupby("signal_date").size().reindex(days,fill_value=0).astype(int)
        masks,v1,v5,rel=input_masks(count,prices,days)
        arms={k:timing.date_events(count.index[masks[k]],sessions,state,portfolio) for k in MODES}
        arms["COUNT_WEIGHTED"]=expand_count_lots(arms["COUNT_WEIGHTED"],count)
        arms["SIGNAL_LOTS"]=[event_map[(r.family,*(getattr(r,k) for k in timing.KEY))]
                             for r in g.itertuples(index=False)]
        profile[cohort]={"count_distribution":{str(k):int(v) for k,v in count.value_counts().sort_index().items()},
                         "missing_vix1":int(v1.isna().sum()),"missing_vix5":int(v5.isna().sum()),
                         "missing_relative":int(rel.isna().sum()),
                         "etf_profiles_20bp":profiles(count,masks,prices,sessions,days)}
        for cap in (3,5):
            for cost in (20,40,80):
                for etf in timing.ETFS:
                    curves={}
                    for mode in MODES:
                        ev=arms[mode]
                        c,h,skip=timing.simulate(ev,prices,sessions,portfolio,cohort,cap,cost,etf)
                        m=portfolio.performance(c);curves[mode]=c
                        rows.append(dict(cohort=cohort,cap=cap,cost_bp=cost,etf=etf,mode=mode,
                                         signal_days=len({x["signal_date"] for x in ev}),candidate_lots=len(ev),
                                         fills=len(h),skips=skip,**m))
                        if mode in ("MARKET_DATE","SIGNAL_DATE","SIGNAL_LOTS"):
                            old=ref[(cohort,cap,cost,mode+"_"+etf)]
                            err=max(abs(m[k]-old[k]) for k in ("total_return","max_close_drawdown","average_gross_exposure"))
                            if err>1e-10 or len(h)!=old["fills"]:
                                raise ValueError("PR1280_PARITY")
                            max_error=max(max_error,err);audits+=1
                    if (cohort,cap,cost,etf)==("EXCLUDE_HIGH_RISK",5,20,"SMH"):
                        for x,y in (("BREADTH_GE2","SIGNAL_DATE"),("COUNT_WEIGHTED","SIGNAL_DATE"),
                                    ("VIX5_FALL","SIGNAL_DATE"),("SMH_LEAD","SMH_LAG")):
                            stress.append(dict(contrast=x+" minus "+y,**timing.paired_blocks(curves[x],curves[y],20)))
    if (len(rows),audits,len(stress))!=(360,108,4):
        raise ValueError("SCENARIO_COVERAGE")
    return dict(schema="kalman-bear-intensity-v1",research_only=True,approved_live=False,
                new_holdout=False,source_finality_certified=False,production_writes=False,
                source_run_id=timing.RUN_ID,artifact_ids=timing.ARTIFACTS,member_digests=timing.EXPECTED,
                sessions=len(sessions),market_gate_days=len(days),prior_report_sha256=PRIOR_SHA,
                prior_scenario_parity=audits,prior_max_error=max_error,profiles=profile,
                scenarios=rows,stress=stress,
                limitations=["Frozen nonoverlap candidates, not the full raw model breadth.",
                "Signal dates and exposure differ across modes; comparisons are not causal.",
                "Count weighting uses up to three independent equal-fraction ETF lots per date; actual capacity still limits entries.",
                "New context features lag on SPY session grid, missing values abstain. Original provider-row gate unchanged.",
                "Inspected historical data, sparse and overlapping market episodes, no new holdout, source/listing/PIT HOLD."])


def main():
    p=argparse.ArgumentParser()
    for k in ("data","results","original-source","prior","out"):
        p.add_argument("--"+k,required=True)
    a=p.parse_args()
    b=Path(a.prior).read_bytes()
    if hashlib.sha256(b).hexdigest()!=PRIOR_SHA:
        raise ValueError("PRIOR_REPORT_HASH")
    timing.verified_directory(a.data,"data")
    payload=timing.verified_directory(a.results,"results")
    train=timing.load_original(a.original_source)
    import portfolio
    root=Path(a.data)/"market"
    prices={s:train.load_bars(train.market_file(root,s))[["open","close"]]
            for s in timing.CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    n=0
    for symbol,price in prices.items():
        if symbol=="^VIX":
            continue
        f=pd.read_csv(io.BytesIO(payload["research/factor_lineage/"+symbol.lower()+".csv.gz"]),compression="gzip")
        if not np.array_equal(price.index.strftime("%Y-%m-%d"),f.session) or not np.allclose(price.close,f.daily20_adjusted_close,rtol=0,atol=1e-7):
            raise ValueError("CLOSE_LINEAGE")
        n+=len(f)
    if (len(prices),n)!=(26,59150):
        raise ValueError("PRICE_COVERAGE")
    report=run(prices,payload,portfolio,json.loads(b))
    report["lineage_close_rows"]=n
    out=Path(a.out);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print("FROZEN_BEAR_INTENSITY_RESEARCH_ONLY",len(report["scenarios"]),report["prior_scenario_parity"],report["prior_max_error"])

if __name__=="__main__":
    main()
