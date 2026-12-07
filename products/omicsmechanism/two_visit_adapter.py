"""Synthetic two-visit association, positive-count log ratio, descriptive only."""
import math


def require(ok, message):
    if not ok:
        raise ValueError(message)


def valid_id(x):
    return type(x) is str and bool(x) and x == x.strip()


def index(rows, count):
    require(type(rows) is list and 8 <= len(rows) <= 2000, 'row count')
    out, samples = {}, set()
    for r in rows:
        require(type(r) is dict and set(r) == {'sample','subject','visit','value'}, 'row schema')
        s, u, v, x = (r[k] for k in ('sample','subject','visit','value'))
        require(all(valid_id(i) for i in (s,u,v)), 'invalid ID')
        require(s not in samples and (u,v) not in out, 'duplicate sample or subject visit')
        if count:
            require(type(x) is list and len(x) == 2 and all(type(k) is int and 0 < k <= 10**12 for k in x), 'positive target/reference counts required')
            value = math.log(x[0])-math.log(x[1])
        else:
            require(type(x) in (int,float) and abs(x) <= 10**12 and math.isfinite(x), 'invalid host value')
            value = float(x)
        samples.add(s)
        out[u,v] = (s,value)
    return out


def correlation(a,b):
    def unit(x):
        shifted = [v-x[0] for v in x]
        mean = math.fsum(shifted)/len(x)
        z = [v-mean for v in shifted]
        norm = math.hypot(*z)
        return [v/norm for v in z] if norm else None
    x,y = unit(a),unit(b)
    return None if x is None or y is None else max(-1.,min(1.,math.fsum(i*j for i,j in zip(x,y))))


def analyze(host, microbe, *, visits, target, reference, data_class):
    require(data_class == 'synthetic', 'synthetic only')
    require(type(visits) is tuple and len(visits)==2 and all(valid_id(v) for v in visits) and visits[0]!=visits[1], 'two ordered visits required')
    require(valid_id(target) and valid_id(reference) and target!=reference, 'distinct target/reference required')
    h,m = index(host,False),index(microbe,True)
    require(set(h)==set(m), 'unmatched host/microbe keys')
    subjects = sorted({u for u,v in h})
    require(len(subjects)>=4 and set(h)=={(u,v) for u in subjects for v in visits}, 'incomplete or extra visit')
    pairs=[]
    for u in subjects:
        a,b = (h[u,v] for v in visits)
        c,d = (m[u,v] for v in visits)
        pairs.append(dict(subject=u,host_samples=[a[0],b[0]],microbe_samples=[c[0],d[0]],host_change=b[1]-a[1],microbe_logratio_change=d[1]-c[1],host_mean=(a[1]+b[1])/2,microbe_logratio_mean=(c[1]+d[1])/2))
    result={}
    for name, x,y in [('within_change','host_change','microbe_logratio_change'),('between_mean','host_mean','microbe_logratio_mean')]:
        r=correlation([p[x] for p in pairs],[p[y] for p in pairs])
        result[name]=dict(r=r,status='DESCRIPTIVE_ONLY' if r is not None else 'CONSTANT_NOT_TESTED')
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',scientific_validation='HOLD',external_ingestion='DENY',association_inference_authorized=False,causal_inference_authorized=False,host_inference='DENY',n_subjects=len(subjects),visits=list(visits),target=target,reference=reference,pairs=pairs,results=result)
