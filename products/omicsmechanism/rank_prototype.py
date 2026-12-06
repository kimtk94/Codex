"""Synthetic-only preranked enrichment and signed-mean baseline prototypes.

Pure numerical functions: not an ingestion entry point or scientific validation.
Gene-set permutation assumes exchangeable genes, not biological replicates.
"""
import math
import random
import itertools
from engine import require, bh

VERSION = "0.1.0"

def ranking(stats):
    require(isinstance(stats,dict) and len(stats)>=3, "at least three ranked genes")
    require(all(isinstance(g,str) and g and g.strip()==g and type(v) in (int,float)
                and math.isfinite(v) for g,v in stats.items()), "invalid ranked statistic")
    require(len(set(stats.values()))==len(stats), "tied ranks require separate sensitivity review")
    return sorted(stats,key=lambda g:-stats[g])

def es_from_positions(values, positions, weight=1):
    """Sparse running sum: extrema occur before/after hits."""
    require(weight in (0,1), "weight must be 0 or 1")
    n=len(values); hits=sorted(positions); k=len(hits)
    require(0<k<n and len(set(hits))==k and all(type(i) is int and 0<=i<n for i in hits),"invalid hit positions")
    weights=[abs(values[i]) if weight else 1.0 for i in hits]
    total=math.fsum(weights)
    require(math.isfinite(total) and total>0,"zero or nonfinite hit weights")
    pos=neg=0.0; pos_idx=neg_idx=-1; accum=0.0
    for j,(i,w) in enumerate(zip(hits,weights)):
        before=accum-(i-j)/(n-k)
        if before<neg:
            neg,neg_idx=before,i
        accum+=w/total
        after=accum-(i-j)/(n-k)
        if after>pos:
            pos,pos_idx=after,i
    if abs(pos-abs(neg))<=1e-12:
        return 0.0, []
    if pos>abs(neg):
        return min(1.,pos),[i for i in hits if i<=pos_idx]
    return max(-1.,neg),[i for i in hits if i>=neg_idx]

def null_scores(values,k,weight,permutations,seed,exact_limit=10000):
    n=len(values); space=math.comb(n,k)
    exact=space<=exact_limit
    if exact:
        samples=itertools.combinations(range(n),k)
    else:
        rng=random.Random(seed)
        samples=(rng.sample(range(n),k) for _ in range(permutations))
    return [es_from_positions(values,s,weight)[0] for s in samples],exact

def prerank(stats,sets,min_size=2,max_size=500,min_coverage=.5,weight=1,permutations=999,seed=7304):
    require(type(permutations) is int and permutations>=99,"at least 99 permutations")
    require(type(seed) is int,"integer seed required")
    require(type(min_size) is int and type(max_size) is int and 1<=min_size<=max_size,"invalid size filter")
    require(type(min_coverage) in (int,float) and 0<min_coverage<=1,"invalid coverage")
    require(type(weight) is int and weight in (0,1),"invalid weight")
    order=ranking(stats); n=len(order); values=[stats[g] for g in order]
    require(isinstance(sets,dict) and sets and all(isinstance(k,str) and k for k in sets),"invalid sets")
    index={g:i for i,g in enumerate(order)}
    cache={}; rows=[]
    for name,members in sorted(sets.items()):
        require(isinstance(members,(list,set,tuple)) and members and all(isinstance(g,str) and g for g in members),"invalid members")
        require(len(set(members))==len(members),"duplicate members")
        hits=sorted(index[g] for g in members if g in index)
        k=len(hits); coverage=k/len(members)
        row=dict(pathway=name,total_members=len(members),mapped_members=k,coverage=coverage,
                 es=None,nes=None,pvalue=None,bh_q=None,leading_edge=[],status="NOT_TESTED")
        rows.append(row)
        if not min_size<=k<=max_size or k==n or coverage<min_coverage:
            row["reason"]="size_or_coverage";continue
        if weight and any(v==0 for v in values):
            # A random set of all-zero weights is undefined. Reject if possible.
            require(sum(v==0 for v in values)<k,"null can contain only zero weights")
        es,edge=es_from_positions(values,hits,weight)
        if k not in cache:
            cache[k]=null_scores(values,k,weight,permutations,seed+k)
        null,exact=cache[k]
        row.update(es=es,leading_edge=[order[i] for i in edge],null_mode="exact" if exact else "monte_carlo",null_draws=len(null))
        if es==0:
            row.update(nes=0.,pvalue=1.,status="TESTED",same_sign_null=0);continue
        same=[abs(v) for v in null if v*es>0]
        if not same:
            row["reason"]="no_same_sign_null";continue
        exceed=sum(v>=abs(es)-1e-12 for v in same)
        row.update(nes=es/(math.fsum(same)/len(same)),same_sign_null=len(same),
                   pvalue=exceed/len(same) if exact else (exceed+1)/(len(same)+1),status="TESTED")
    tested=[r for r in rows if r["status"]=="TESTED"]
    for row,q in zip(tested,bh([r["pvalue"] for r in tested])):
        row["bh_q"]=q
    return {"method":"weighted_prerank_gene_set_null","weight":weight,"seed":seed,
            "permutations_requested":permutations,"tested_family_size":len(tested),
            "bh_scope":"tested pathways only; not Broad pooled NES FDR",
            "interpretation":"rank enrichment, not causal pathway activity","rows":rows}

def signed_mean(stats,regulons,min_size=2,min_coverage=.5):
    """Signed mean target statistic; descriptive baseline, no p-values."""
    ranking(stats)
    require(type(min_size) is int and min_size>=1 and type(min_coverage) in (int,float)
            and 0<min_coverage<=1,"invalid filter")
    require(isinstance(regulons,dict) and regulons and all(isinstance(k,str) and k for k in regulons),"invalid regulons")
    rows=[]
    for regulator,edges in sorted(regulons.items()):
        require(isinstance(edges,list) and edges,"invalid edges")
        seen=set(); eligible=[]
        for edge in edges:
            require(isinstance(edge,(tuple,list)) and len(edge)==2,"invalid edge")
            gene,sign=edge
            require(isinstance(gene,str) and gene and gene not in seen,"duplicate or invalid target")
            require(type(sign) is int and sign in (-1,1),"invalid sign")
            seen.add(gene)
            if gene!=regulator:
                eligible.append((gene,sign))
        mapped=[(g,s) for g,s in eligible if g in stats]
        coverage=len(mapped)/len(eligible) if eligible else 0.
        score=math.fsum(stats[g]*s for g,s in mapped)/len(mapped) if len(mapped)>=min_size and coverage>=min_coverage else None
        rows.append(dict(regulator=regulator,eligible_targets=len(eligible),mapped_targets=len(mapped),coverage=coverage,
                         self_targets_excluded=len(edges)-len(eligible),score=score,
                         direction="positive" if score is not None and score>0 else "negative" if score is not None and score<0 else "zero" if score==0 else "not_tested",
                         status="DESCRIPTIVE" if score is not None else "NOT_TESTED"))
    return {"method":"signed_mean_baseline","interpretation":"inferred target concordance; no significance or causality","rows":rows}
