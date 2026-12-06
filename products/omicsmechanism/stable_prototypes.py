"""Synthetic numerical alternatives; no scientific or external-data authorization."""
import math
from fractions import Fraction
from itertools import combinations, product
from input_preflight import sample_preflight, ids, matrix, require


def exact_family(meta, expression, regulons):
    require(type(meta) is dict and type(expression) is list, 'invalid input')
    require(type(meta.get('samples')) is list and type(meta.get('genes')) is list, 'invalid dimensions')
    n,g=len(meta['samples']),len(meta['genes'])
    require(4<=n<=24 and 1<=g<=10000, 'dimension cap')
    try:
        gate=sample_preflight(meta,expression)
    except (TypeError,KeyError,OverflowError) as exc:
        raise ValueError('malformed input') from exc
    require(type(regulons) is dict and 1<=len(regulons)<=32, 'family cap')
    names=sorted(ids(list(regulons)))
    k=gate['allocations']
    require(k<=50000, 'exact allocation cap')
    require(k*n*len(names)<=2000000, 'work cap')
    index={gene:i for i,gene in enumerate(meta['genes'])}
    strata={}
    for i,s in enumerate(meta['samples']):
        key=s['subject'] if meta['design']=='paired' else s.get('block','all')
        strata.setdefault(key,[]).append(i)
    blocks=list(strata.values())
    obs=[tuple(i for i in b if meta['samples'][i]['group']==meta['numerator']) for b in blocks]
    den=math.lcm(*(v for b,a in zip(blocks,obs) for v in (len(a),len(b)-len(a))))
    rows=[]
    for name in names:
        t=regulons[name]
        require(type(t) is dict and t and all(v in index and type(s) is int and s in (-1,1) for v,s in t.items()), 'invalid target')
        # Exact represented input, not recovery of precision lost before ingestion.
        scores=[sum((Fraction(expression[index[v]][j])*s for v,s in t.items()),Fraction()) for j in range(n)]
        scale=math.lcm(*(s.denominator for s in scores))
        z=[int(s*scale) for s in scores]
        totals=[sum(z[i] for i in b) for b in blocks]
        def stat(assignment):
            val=0
            for a,b,total in zip(assignment,blocks,totals):
                u=sum(z[i] for i in a)
                val+=u*(den//len(a))-(total-u)*(den//(len(b)-len(a)))
            return val
        observed=stat(obs)
        extreme=total=0
        for assignment in product(*(combinations(b,len(a)) for b,a in zip(blocks,obs))):
            total+=1; extreme+=abs(stat(assignment))>=abs(observed)
        require(total==k and extreme>=1,'allocation mismatch')
        rows.append(dict(regulator=name,effect=float(Fraction(observed,scale*den*len(blocks)*len(t))),extreme=extreme,p=float(Fraction(extreme,k))))
    ordered=sorted(rows,key=lambda r:(r['extreme'],r['regulator']))
    m=len(rows); harmonic=sum((Fraction(1,i) for i in range(1,m+1)),Fraction())
    for label,factor in [('bh',Fraction(1)),('by',harmonic)]:
        q=Fraction(1)
        for rank in range(m,0,-1):
            row=ordered[rank-1]; q=min(q,Fraction(row['extreme'],k)*m*factor/rank)
            row[label]=float(q)
    return dict(status='SYNTHETIC_ONLY',allocations=k,rows=rows,scientific_significance_authorized=False)


def relative_zero_clr(features, counts, delta):
    """Fixed relative zero mass, not a model for structural absence."""
    ids(features)
    require(type(counts) is list and 2<=len(counts)<=200 and len(features)<=10000,'dimension cap')
    matrix(counts,len(features),counts=True)
    require(all(sum(r)>0 for r in counts),'zero depth')
    require(type(delta) in (int,float) and math.isfinite(delta) and 0<delta<1,'invalid delta')
    keep=[i for i,c in enumerate(zip(*counts)) if any(c)]
    require(len(keep)>=2,'fewer than two nonempty features')
    clr=[]
    for row in counts:
        total=sum(row); zeros=sum(row[i]==0 for i in keep)
        require(zeros*delta<1,'zero mass exceeds composition')
        p=[delta if row[i]==0 else row[i]/total*(1-zeros*delta) for i in keep]
        logs=[math.log(v) for v in p]; mean=math.fsum(logs)/len(logs)
        clr.append([v-mean for v in logs])
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',features=[features[i] for i in keep],removed_all_zero=[v for i,v in enumerate(features) if i not in keep],delta=delta,clr=clr,association_inference_authorized=False)
