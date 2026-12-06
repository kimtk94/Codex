"""Paired evaluation using one immutable regulator universe and common case list.
Synthetic-only validation; no external data or model inference.
"""
import random
import math
from collections import defaultdict
from benchmark_metrics import require, score_case, null_summary

def quantile(x,p):
    x=sorted(x); pos=(len(x)-1)*p; lo=int(pos); hi=min(lo+1,len(x)-1)
    return x[lo]+(x[hi]-x[lo])*(pos-lo)

def paired_mrr(cases, universe, methods, primary, baseline, seed=7303, draws=10000):
    require(isinstance(methods,list) and len(set(methods))==len(methods) and primary in methods and baseline in methods and primary!=baseline,"invalid methods")
    require(isinstance(universe,list) and universe and len(set(universe))==len(universe),"invalid universe")
    require(isinstance(cases,list) and cases,"missing cases")
    require(type(draws) is int and draws>=1000,"insufficient bootstrap draws")
    seen=set(); group=defaultdict(list); per_method={m:defaultdict(list) for m in methods}
    for case in cases:
        key=(case["study"],case["contrast"])
        require(all(isinstance(x,str) and x for x in key) and key not in seen,"duplicate/invalid case")
        seen.add(key)
        require(case["universe"]==universe,"universe differs from frozen order")
        require(set(case["scores_by_method"])==set(methods),"missing method: use explicit empty scores for failure")
        values={}
        for m in methods:
            v=score_case(case["target"],case["expected_sign"],universe,case["scores_by_method"][m])
            values[m]=v["mrr"];per_method[m][key[0]].append(v)
        group[key[0]].append(values[primary]-values[baseline])
    studies=sorted(group); n=len(studies)
    diff=[sum(group[s])/len(group[s]) for s in studies]
    point=sum(diff)/n
    summaries={}
    for m in methods:
        summaries[m]={f:sum(sum(v[f] for v in per_method[m][s])/len(per_method[m][s]) for s in studies)/n for f in ("mrr","covered","direction_correct","top1","top5","top10")}
    # Study-cluster resampling; descriptive only until at least 10 independent study groups.
    ci=None
    if n>=2:
        rng=random.Random(seed)
        boot=[sum(rng.choice(diff) for _ in range(n))/n for _ in range(draws)]
        ci=[quantile(boot,.025),quantile(boot,.975)]
    N=len(universe)
    return dict(studies=n,contrasts=len(cases),primary=primary,baseline=baseline,
                study_macro_delta_mrr=point,bootstrap_percentile_ci95=ci,
                uncertainty_status="DESCRIPTIVE_ONLY_SMALL_N" if n<10 else "ESTIMATED_NOT_SCIENTIFIC_PASS",
                seed=seed,draws=draws,per_study_delta=dict(zip(studies,diff)),
                methods=summaries,random_expected_mrr=sum(1/i for i in range(1,N+1))/N,
                random_expected_top5=min(5,N)/N)

def evaluate_null(cases, min_evaluated=30, alpha=.05):
    result=null_summary(cases,alpha)
    result["completeness"]=result["evaluated"]/result["total"]
    result["status"]="INSUFFICIENT" if result["missing"] or result["evaluated"]<min_evaluated else "DESCRIPTIVE"
    # Wilson interval assumes independent control contrasts; report as descriptive.
    n=result["evaluated"]
    if n:
        p=result["rate"];z=1.959963984540054
        center=(p+z*z/(2*n))/(1+z*z/n)
        half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
        result["wilson95"]=[max(0.,center-half),min(1.,center+half)]
    else:
        result["wilson95"]=None
    return result
