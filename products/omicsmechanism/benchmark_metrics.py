"""Offline benchmark metrics; no external data acquisition or model inference."""
import math
from collections import defaultdict

def require(ok, message):
    if not ok:
        raise ValueError(message)

def finite(x):
    return type(x) in (int,float) and math.isfinite(x)

def score_case(target, expected_sign, universe, scores):
    """Common fixed universe; missing scores rank after all scored targets.
    An uncovered target receives zero recovery credit; ties are averaged.
    """
    require(isinstance(universe, list) and universe and all(isinstance(x,str) and x for x in universe)
            and len(set(universe))==len(universe), "invalid universe")
    require(target in universe and type(expected_sign) is int and expected_sign in (-1,1), "invalid target/sign")
    require(isinstance(scores,dict) and set(scores)<=set(universe) and all(finite(x) for x in scores.values()), "invalid scores")
    result=dict(covered=target in scores,mrr=0.0,top1=0.0,top5=0.0,top10=0.0,direction_correct=0)
    if target not in scores:
        return result
    value=scores[target]
    greater=sum(abs(x)>abs(value) for x in scores.values())
    ties=sum(abs(x)==abs(value) for x in scores.values())
    first,last=greater+1,greater+ties
    result.update(mrr=sum(1/r for r in range(first,last+1))/ties,
                  direction_correct=int(value*expected_sign>0),rank_first=first,rank_last=last)
    for k in (1,5,10):
        result[f"top{k}"]=max(0,min(k,last)-first+1)/ties
    return result

def macro_summary(cases):
    """Average contrast metrics within study, then give each study equal weight."""
    require(isinstance(cases,list) and cases,"empty cases")
    groups=defaultdict(list); seen=set()
    fields=("mrr","top1","top5","top10","direction_correct","covered")
    for case in cases:
        require(isinstance(case,dict) and isinstance(case.get("study"),str) and case["study"]
                and isinstance(case.get("contrast"),str) and case["contrast"],"missing case identity")
        key=(case["study"],case["contrast"])
        require(key not in seen,"duplicate contrast")
        seen.add(key)
        groups[case["study"]].append(score_case(case["target"],case["expected_sign"],case["universe"],case["scores"]))
    study={k:{f:sum(x[f] for x in rows)/len(rows) for f in fields} for k,rows in sorted(groups.items())}
    covered=sum(x["covered"] for rows in groups.values() for x in rows)
    directions=sum(x["direction_correct"] for rows in groups.values() for x in rows)
    return {"studies":len(groups),"contrasts":len(cases),"study_macro":{f:sum(x[f] for x in study.values())/len(study) for f in fields},
            "per_study":study,"covered_contrasts":covered,"direction_among_covered":directions/covered if covered else None}

def null_summary(cases, alpha=.05):
    require(finite(alpha) and 0<alpha<1 and isinstance(cases,list) and cases,"invalid null input")
    seen=set(); evaluated=0; false_positive=0
    for case in cases:
        key=(case["study"],case["contrast"])
        require(key not in seen,"duplicate null contrast"); seen.add(key)
        q=case["qvalues"]
        if q is None:
            continue
        require(isinstance(q,dict) and q and all(finite(x) and 0<=x<=1 for x in q.values()),"invalid q values")
        require(isinstance(case["universe"],list) and len(case["universe"])==len(set(case["universe"]))
                and set(q)==set(case["universe"]),"incomplete null test family")
        evaluated+=1
        false_positive+=any(x<=alpha for x in q.values())
    return {"total":len(cases),"evaluated":evaluated,"missing":len(cases)-evaluated,
            "any_significant":false_positive,"rate":false_positive/evaluated if evaluated else None}

def check_split(calibration, holdout):
    """Fail on shared study, sample, or control pool identifiers across splits."""
    for field in ("study","sample_ids","control_pool_ids"):
        def values(rows):
            out=set()
            for row in rows:
                v=row[field]
                if field=="study":
                    require(isinstance(v,str) and v,"missing study")
                    out.add(v)
                else:
                    require(isinstance(v,list) and v and all(isinstance(x,str) and x for x in v),"missing split IDs")
                    out.update(v)
            return out
        require(not (values(calibration)&values(holdout)),"split leakage: "+field)
    require(calibration and holdout,"empty split")
    return True
