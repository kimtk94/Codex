"""Signed target concordance, conditional competitive gene-label null.

Offline numerical prototype; not a biological activity estimate or ingestion gate.
Null preserves mapped positive/negative target counts and eligible universe.
"""
import itertools
import math
import random
import hashlib
from engine import require,bh

VERSION="0.1.0"

def evaluate(stats, regulons, min_size=2, min_coverage=.5, permutations=999,
             seed=7306, excluded_genes=()):
    require(isinstance(stats,dict) and len(stats)>=3,"invalid statistics")
    require(all(isinstance(g,str) and g and g==g.strip() and type(v) in (int,float)
                and math.isfinite(v) for g,v in stats.items()),"invalid statistic")
    require(isinstance(regulons,dict) and regulons and all(isinstance(r,str) and r and r==r.strip() for r in regulons),"invalid regulons")
    require(type(min_size) is int and min_size>=1 and type(min_coverage) in (int,float) and 0<min_coverage<=1,"invalid coverage settings")
    require(type(permutations) is int and 99<=permutations<=100000 and type(seed) is int,"invalid permutation settings")
    require(isinstance(excluded_genes,(tuple,list,set)) and all(isinstance(g,str) and g for g in excluded_genes),"invalid exclusions")
    excluded=set(excluded_genes); rows=[]
    for reg,edges in sorted(regulons.items()):
        require(isinstance(edges,list) and edges,"empty regulon")
        seen=set(); eligible=[]; excluded_edges=0
        for edge in edges:
            require(isinstance(edge,(tuple,list)) and len(edge)==2,"invalid edge")
            gene,sign=edge
            require(isinstance(gene,str) and gene and gene==gene.strip() and gene not in seen,"duplicate or invalid target")
            require(type(sign) is int and sign in (-1,1),"invalid sign")
            seen.add(gene)
            if gene==reg or gene in excluded:
                excluded_edges+=1
            else:
                eligible.append((gene,sign))
        pool=sorted(set(stats)-excluded-{reg})
        mapped=sorted((g,s) for g,s in eligible if g in stats)
        k=len(mapped); plus=sum(s==1 for g,s in mapped); minus=k-plus
        coverage=k/len(eligible) if eligible else 0.
        row=dict(regulator=reg,eligible_targets=len(eligible),mapped_targets=k,positive_targets=plus,
                 negative_targets=minus,excluded_edges=excluded_edges,coverage=coverage,
                 null_universe_size=len(pool),raw_signed_mean=None,null_expected_mean=None,
                 centered_scaled_score=None,scale=None,p_two_sided=None,bh_q=None,by_q=None,
                 direction="not_tested",status="NOT_TESTED")
        rows.append(row)
        if k<min_size or coverage<min_coverage or k>len(pool):
            row["reason"]="size_or_coverage";continue
        scale=max(abs(stats[g]) for g in pool)
        if not scale or len({stats[g] for g in pool})==1:
            row["reason"]="constant_null_universe";continue
        values=[stats[g]/scale for g in pool]
        index={g:i for i,g in enumerate(pool)}
        expected=(plus-minus)/k*(math.fsum(values)/len(values))
        observed=math.fsum(s*values[index[g]] for g,s in mapped)/k
        centered=observed-expected
        space=math.comb(len(pool),plus)*math.comb(len(pool)-plus,minus)
        if space<=1:
            row["reason"]="degenerate_assignment_space";continue
        exact=space<=10000
        if exact:
            def assignments():
                for pos in itertools.combinations(range(len(pool)),plus):
                    remaining=sorted(set(range(len(pool)))-set(pos))
                    for neg in itertools.combinations(remaining,minus):
                        yield pos,neg
        else:
            derived=int.from_bytes(hashlib.sha256((str(seed)+"\0"+reg).encode()).digest()[:8],"big")
            rng=random.Random(derived)
            def assignments():
                for _ in range(permutations):
                    chosen=rng.sample(range(len(pool)),k)
                    yield chosen[:plus],chosen[plus:]
        count=exceed=0
        for pos,neg in assignments():
            v=math.fsum([values[i] for i in pos]+[-values[i] for i in neg])/k-expected
            count+=1
            exceed+=abs(v)>=abs(centered)-1e-12
        p=exceed/count if exact else (exceed+1)/(count+1)
        row.update(raw_signed_mean=observed*scale,null_expected_mean=expected*scale,
                   centered_scaled_score=centered,scale=scale,p_two_sided=p,
                   direction="positive" if centered>1e-12 else "negative" if centered< -1e-12 else "zero",
                   status="TESTED",null_mode="exact" if exact else "monte_carlo",null_draws=count,
                   assignment_space=space)
    tested=[r for r in rows if r["status"]=="TESTED"]
    harmonic=math.fsum(1/i for i in range(1,len(tested)+1))
    for row,q in zip(tested,bh([r["p_two_sided"] for r in tested])):
        row["bh_q"]=q;row["by_q"]=min(1.,q*harmonic)
    return dict(method="signed_mean_centered_competitive_null",version=VERSION,seed=seed,
                permutations_requested=permutations,excluded_genes=sorted(excluded),
                tested_family_size=len(tested),primary_adjustment="BY",
                interpretation="relative signed target concordance; gene exchangeability assumption; no causal activity or biological replicate inference",
                rows=rows)
