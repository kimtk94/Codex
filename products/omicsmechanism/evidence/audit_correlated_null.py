"""Synthetic stress test for competitive gene-label null under correlated targets.
Global biological null in every trial. Not real-data calibration.
"""
import json
import math
import random
import signed_null

SEED=7315
TRIALS=300
PERMUTATIONS=399
N=100
BLOCK=10
RHO=(0.,.3,.7)

def wilson(k,n):
    z=1.959963984540054
    p=k/n; den=1+z*z/n
    center=(p+z*z/(2*n))/den
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [center-half,center+half]

def run():
    rng=random.Random(SEED)
    # Common random numbers across rho; each replicate independent.
    noise=[([rng.gauss(0,1) for _ in range(N//BLOCK)],[rng.gauss(0,1) for _ in range(N)]) for _ in range(TRIALS)]
    genes=[f"G{i:03d}" for i in range(N)]
    regulon={"R":[(g,1) for g in genes[:BLOCK]]}
    rows=[]
    for rho in RHO:
        pvalues=[]
        for i,(latent,error) in enumerate(noise):
            stats={g:math.sqrt(rho)*latent[j//BLOCK]+math.sqrt(1-rho)*error[j] for j,g in enumerate(genes)}
            row=signed_null.evaluate(stats,regulon,permutations=PERMUTATIONS,seed=SEED+i)["rows"][0]
            assert row["status"]=="TESTED"
            pvalues.append(row["p_two_sided"])
        k=sum(p<=.05 for p in pvalues)
        rows.append(dict(rho=rho,rejections=k,trials=TRIALS,rate=k/TRIALS,wilson95=wilson(k,TRIALS),pvalues=pvalues))
    return dict(data_class="synthetic_global_null",seed=SEED,genes=N,block_size=BLOCK,positive_targets=BLOCK,negative_targets=0,
                trials_per_rho=TRIALS,permutations=PERMUTATIONS,alpha=.05,
                note="Fixed same-block regulon; correlated normal gene statistics with no mean effects. Competitive null does not preserve correlation. No biological claims.",
                rows=rows)
if __name__=="__main__": print(json.dumps(run(),sort_keys=True,allow_nan=False))
