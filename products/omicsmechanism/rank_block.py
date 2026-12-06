"""Tie-invariant, two-sided preranked enrichment prototype (synthetic validation only).

Evaluate the running sum at boundaries of equal-statistic blocks. This is a
distinct statistic, not claimed equivalent to Broad GSEA. Under a uniform
gene-set null, abs maximum running deviation is the primary test statistic.
"""
import itertools
import math
import random
from collections import defaultdict
from engine import require, bh

VERSION = "0.2.0"

def prepare(stats):
    require(isinstance(stats,dict) and len(stats)>=3,"at least three ranked genes")
    require(all(isinstance(g,str) and g and g==g.strip() and type(v) in (int,float)
                and math.isfinite(v) for g,v in stats.items()),"invalid statistic")
    order=sorted(stats,key=lambda g:(-stats[g],g))
    values=[stats[g] for g in order]
    require(values[0]!=values[-1],"constant ranks uninformative")
    starts=[]; ends=[]; i=0
    while i<len(order):
        j=i+1
        while j<len(order) and values[j]==values[i]:
            j+=1
        starts.extend([i]*(j-i)); ends.extend([j]*(j-i)); i=j
    return order,values,starts,ends

def block_es(values,starts,ends,positions,weight=1):
    n=len(values); hits=sorted(positions); k=len(hits)
    require(type(weight) is int and weight in (0,1),"invalid weight")
    require(0<k<n and len(set(hits))==k and all(type(i) is int and 0<=i<n for i in hits),"invalid hits")
    # Scaling avoids overflow for very large but finite input statistics.
    scale=max(abs(values[i]) for i in hits) if weight else 1.
    require(scale>0,"all-zero hit weights")
    weights=[abs(values[i])/scale if weight else 1. for i in hits]
    total=math.fsum(weights)
    groups=defaultdict(list)
    for i,w in zip(hits,weights):
        groups[starts[i]].append(w)
    pos=neg=accum=0.; used=0; peak=trough=None
    for start,group in sorted(groups.items()):
        before=accum-(start-used)/(n-k)
        if before<neg:
            neg=before;trough=start
        used+=len(group);accum+=math.fsum(group)/total
        end=ends[start]
        after=accum-(end-used)/(n-k)
        if after>pos:
            pos=after;peak=end
        if after<neg:
            neg=after;trough=end
    pos=min(1.,pos);neg=max(-1.,neg)
    magnitude=max(pos,-neg)
    ambiguous=abs(pos+neg)<=1e-12
    signed=0. if ambiguous else pos if pos>-neg else neg
    leading=[] if ambiguous else [i for i in hits if i<peak] if signed>0 else [i for i in hits if i>=trough]
    return signed,magnitude,leading

def evaluate(stats,sets,min_size=2,max_size=500,min_coverage=.5,weight=1,permutations=999,seed=7305):
    require(type(min_size) is int and type(max_size) is int and 1<=min_size<=max_size,"invalid size")
    require(type(min_coverage) in (int,float) and 0<min_coverage<=1,"invalid coverage")
    require(type(weight) is int and weight in (0,1),"invalid weight")
    require(type(permutations) is int and permutations>=99 and type(seed) is int,"invalid permutation settings")
    require(isinstance(sets,dict) and sets and all(isinstance(k,str) and k for k in sets),"invalid sets")
    order,values,starts,ends=prepare(stats); n=len(order)
    idx={g:i for i,g in enumerate(order)}; zeros=values.count(0); cache={}; rows=[]
    for name,members in sorted(sets.items()):
        require(isinstance(members,(list,tuple,set)) and members and all(isinstance(g,str) and g for g in members),"invalid members")
        require(len(members)==len(set(members)),"duplicate members")
        hits=[idx[g] for g in members if g in idx]; k=len(hits); coverage=k/len(members)
        row=dict(pathway=name,total_members=len(members),mapped_members=k,coverage=coverage,es=None,
                 absolute_es=None,p_two_sided=None,bh_q=None,leading_edge=[],status="NOT_TESTED")
        rows.append(row)
        if not min_size<=k<=max_size or k==n or coverage<min_coverage:
            row["reason"]="size_or_coverage";continue
        if weight and zeros>=k:
            row["reason"]="zero_weight_sets_possible";continue
        score,mag,edge=block_es(values,starts,ends,hits,weight)
        if k not in cache:
            space=math.comb(n,k);exact=space<=10000
            rng=random.Random(seed+k)
            samples=itertools.combinations(range(n),k) if exact else (rng.sample(range(n),k) for _ in range(permutations))
            cache[k]=([block_es(values,starts,ends,s,weight)[1] for s in samples],exact)
        null,exact=cache[k]
        exceed=sum(x>=mag-1e-12 for x in null)
        row.update(es=score,absolute_es=mag,p_two_sided=exceed/len(null) if exact else (exceed+1)/(len(null)+1),
                   direction="positive" if score>0 else "negative" if score<0 else "ambiguous",
                   leading_edge=[order[i] for i in edge],status="TESTED",
                   null_mode="exact" if exact else "monte_carlo",null_draws=len(null))
    tested=[r for r in rows if r["status"]=="TESTED"]
    for row,q in zip(tested,bh([r["p_two_sided"] for r in tested])):
        row["bh_q"]=q
    return {"method":"tie_block_absolute_es","version":VERSION,"weight":weight,"seed":seed,
            "ranked_genes":n,"tied_genes":sum(ends[i]-starts[i]>1 for i in range(n)),
            "tested_family_size":len(tested),"null":"uniform gene sets, fixed size",
            "interpretation":"rank enrichment; no causal or biological replicate inference",
            "rows":rows}
