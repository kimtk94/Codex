"""Synthetic-only Euclidean CLR randomization; no biological inference authorization."""
import math
from itertools import combinations, product
from input_preflight import ids, require
from stable_prototypes import relative_zero_clr


def clr_randomization(meta, counts, delta=0.01):
    """Partial PERMANOVA on CLR coordinates, restricted to declared assignment strata.

    Dispersion is a separate centroid-distance contrast under joint label
    exchangeability, not a pure equal-dispersion test or vegan PERMDISP.
    """
    keys={'data_class','assay','feature_level','features','samples','design','assignment','numerator','denominator'}
    require(type(meta) is dict and set(meta)==keys,'invalid metadata')
    require(meta['data_class']=='synthetic','synthetic only')
    require((meta['assay'],meta['feature_level']) in (('16S','ASV'),('shotgun','species')),'assay mismatch')
    require(meta['assignment']=='randomized','randomized declaration required')
    design=meta['design']
    require(design in ('independent','paired','blocked'),'unsupported design')
    a,b=ids([meta['numerator'],meta['denominator']])
    samples,features=meta['samples'],meta['features']
    require(type(samples) is list and 4<=len(samples)<=24,'sample cap')
    require(type(features) is list and 2<=len(features)<=1000,'feature cap')
    ids(features)
    n=len(samples)
    require(type(counts) is list and len(counts)==n,'count sample mismatch')
    fields={'id','subject','group'}|({'block'} if design=='blocked' else set())
    require(all(type(s) is dict and set(s)==fields for s in samples),'invalid sample fields')
    ids([s['id'] for s in samples])
    require(all(type(s['subject']) is str and s['subject'] and s['subject'].strip()==s['subject'] and s['group'] in (a,b) for s in samples),'invalid subject/group')
    if design!='paired':
        ids([s['subject'] for s in samples])
    groups={}
    for i,s in enumerate(samples):
        key=s['subject'] if design=='paired' else s.get('block','all')
        require(type(key) is str and key and key.strip()==key,'invalid stratum')
        groups.setdefault(key,[]).append(i)
    blocks=list(groups.values())
    obs=[tuple(i for i in st if samples[i]['group']==a) for st in blocks]
    require(all(0<len(t)<len(st) for st,t in zip(blocks,obs)),'confounded stratum')
    require(sum(map(len,obs))>=2 and n-sum(map(len,obs))>=2,'insufficient replicates')
    if design=='paired':
        require(len(blocks)>=2 and all(len(st)==2 for st in blocks),'incomplete pairs')
    if design=='blocked':
        require(len(blocks)>=2,'at least two blocks')
    df=n-len(blocks)-1
    require(df>0,'no residual degrees of freedom')
    allocations=math.prod(math.comb(len(st),len(t)) for st,t in zip(blocks,obs))
    require(allocations<=50000 and allocations*n*len(features)<=2000000,'permutation work cap')
    z=relative_zero_clr(features,counts,delta)
    x=z['clr']; d=len(z['features'])
    centered=[None]*n
    for st in blocks:
        shift=[[x[i][j]-x[st[0]][j] for j in range(d)] for i in st]
        mean=[math.fsum(row[j] for row in shift)/len(st) for j in range(d)]
        for i,row in zip(st,shift):
            centered[i]=[v-m for v,m in zip(row,mean)]
    total=math.fsum(v*v for row in centered for v in row)
    require(total>0,'zero within-stratum variation')
    norm=math.fsum(len(t)*(len(st)-len(t))/len(st) for st,t in zip(blocks,obs))
    def score(assignment):
        s=math.fsum(math.fsum(centered[i][j] for t in assignment for i in t)**2 for j in range(d))/(norm*total)
        require(0<=s<=1+1e-12,'invalid partial R2')
        return min(s,1.0)
    # Only balanced independent groups have a dispersion contrast in this prototype.
    disp_enabled=design=='independent' and len(obs[0])==n-len(obs[0]) and len(obs[0])>=3
    def dispersion(t):
        other=tuple(i for i in range(n) if i not in t)
        def mean_distance(idx):
            centroid=[math.fsum(centered[i][j] for i in idx)/len(idx) for j in range(d)]
            return math.fsum(math.dist(centered[i],centroid) for i in idx)/len(idx)
        return mean_distance(t)-mean_distance(other)
    observed=score(obs)
    observed_disp=dispersion(obs[0]) if disp_enabled else None
    total_perm=extreme=disp_extreme=0
    for t in product(*(combinations(st,len(o)) for st,o in zip(blocks,obs))):
        total_perm+=1
        extreme+=score(t)>=observed-1e-12
        if disp_enabled:
            disp_extreme+=abs(dispersion(t[0]))>=abs(observed_disp)-1e-12*math.sqrt(total)
    require(total_perm==allocations and extreme>=1,'allocation mismatch')
    return dict(status='SYNTHETIC_ONLY',design=design,metric='aitchison_relative_zero_clr',
                delta=delta,features=z['features'],removed_all_zero=z['removed_all_zero'],
                allocations=allocations,df_residual=df,partial_r2=observed,
                pseudo_f=None if 1-observed<=1e-12 else df*observed/(1-observed),
                pseudo_f_status='UNBOUNDED_OR_NEAR_PERFECT' if 1-observed<=1e-12 else 'FINITE',
                extreme=extreme,p_exact=extreme/allocations,
                dispersion=dict(status='JOINT_NULL_LABEL_CONTRAST' if disp_enabled else 'UNSUPPORTED_DESIGN',
                                mean_distance_difference=observed_disp,
                                extreme=disp_extreme if disp_enabled else None,
                                p_exact=disp_extreme/allocations if disp_enabled else None,
                                pure_dispersion_inference_authorized=False),
                scientific_significance_authorized=False,differential_abundance_authorized=False)
