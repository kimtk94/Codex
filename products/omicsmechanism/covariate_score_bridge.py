"""Synthetic complete-randomization residual-score benchmark; no biological inference."""
from fractions import Fraction as F
from itertools import combinations
from math import comb, lcm
from benchmark_lineage import need, ident
from frozen_benchmark import digest, freeze, evaluate
from sample_score_bridge import pin as sample_pin
from input_preflight import sample_preflight

VERSION='covariate-score-v1'


def pin(config, metadata, covariates):
    h=sample_pin(config,metadata)
    need(type(covariates) is dict and set(covariates)==set(metadata),'covariate roster')
    for k,m in metadata.items():
        n=len(m['samples']); t=sum(s['group']=='T' for s in m['samples'])
        need(m['design']=='independent' and 6<=n<=16,'complete randomization only')
        need(comb(n,t)*n*len(config['benchmark']['universe'])*3<=3000000,'aggregate work cap')
        c=covariates[k]
        need(type(c) is dict and set(c)=={'name','timing','sample_ids','values'},'covariate schema')
        need(ident(c['name']) and c['timing']=='pre_treatment_declared','pre-treatment declaration required')
        need(c['sample_ids']==[s['id'] for s in m['samples']],'covariate axis')
        v=c['values'];need(type(v) is list and len(v)==n and all(type(x) in (int,float) and abs(x)<=1e100 for x in v),'covariate values')
        need(len(set(v))>1,'constant covariate')
    return digest(dict(version=VERSION,sample_pin=h,covariates=covariates,adjustment='BY'))


def exact_residual(score,covariate,treated):
    n=len(score); k=len(treated); a=[F(x) for x in score]; c=[F(x) for x in covariate]
    c=[v-sum(c)/n for v in c]; a=[v-sum(a)/n for v in a]
    den=sum(v*v for v in c);need(den>0,'constant covariate')
    beta=sum(x*y for x,y in zip(a,c))/den
    r=[x-beta*y for x,y in zip(a,c)]
    if not any(r):return None
    scale=lcm(*(v.denominator for v in r)); z=[int(v*scale) for v in r]
    obs=sum(z[i] for i in treated); total=sum(z)
    extreme=sum(abs(n*sum(z[i] for i in u)-k*total)>=abs(n*obs-k*total) for u in combinations(range(n),k))
    allocations=comb(n,k)
    return dict(effect=float(F(n*obs-k*total,scale*k*(n-k))),extreme=extreme,p=float(F(extreme,allocations)),allocations=allocations)


def run(config,metadata,covariates,expected_sha256,inputs):
    need(pin(config,metadata,covariates)==expected_sha256,'frozen covariate configuration mismatch')
    need(type(inputs) is dict and set(inputs)<=set(metadata),'unexpected case')
    spec=config['benchmark']; regs=config['prior']['regulons']; outcomes=[]; ledger=[]
    for row in spec['roster']:
        k=row['case_id']
        if k not in inputs:continue
        m=metadata[k]; x=inputs[k]; c=covariates[k]['values']; target=row['target']
        need(type(x) is dict and set(x)=={'gene_ids','sample_ids','expression'},'matrix schema')
        need(x['gene_ids']==m['genes'] and x['sample_ids']==[s['id'] for s in m['samples']],'matrix axis')
        sample_preflight(m,x['expression']); n=len(m['samples']); treated=[i for i,s in enumerate(m['samples']) if s['group']=='T']
        expr={g:[F(v) for v in a] for g,a in zip(m['genes'],x['expression'])}
        families={method:{} for method in spec['methods']}; edges={}
        for reg,prior in sorted(regs.items()):
            eligible=[e for e in prior if e['gene'] not in {reg,target}]; mapped=[e for e in eligible if e['gene'] in expr]
            coverage=len(mapped)/len(eligible) if eligible else 0.
            if len(mapped)>=2 and coverage>=.5:
                for method in ('signed_mean','unsigned_mean'):
                    families[method][reg]=[sum(expr[e['gene']][j]*(e['sign'] if method=='signed_mean' else 1) for e in mapped)/len(mapped) for j in range(n)]
            if reg in expr:families['self_expression'][reg]=expr[reg]
            edges[reg]=dict(excluded=sorted(e['edge_id'] for e in prior if e not in eligible),mapped=sorted(e['edge_id'] for e in mapped),missing=sorted(e['edge_id'] for e in eligible if e not in mapped),coverage=coverage)
        by={}; diagnostics={}
        for method,family in families.items():
            result={reg:exact_residual(score,c,treated) for reg,score in family.items()}
            valid={reg:v for reg,v in result.items() if v is not None}; count=len(valid)
            harmonic=sum((F(1,i) for i in range(1,count+1)),F(0)); q=F(1)
            ordered=sorted(valid,key=lambda r:(valid[r]['extreme'],r))
            for i in range(count,0,-1):
                v=valid[ordered[i-1]];q=min(q,F(v['extreme'],v['allocations'])*count*harmonic/i);v['by']=float(q)
            complete=set(valid)==set(spec['universe'])
            by[method]={r:v['effect'] for r,v in valid.items()} if row['role']=='perturbation' else ({r:v['by'] for r,v in valid.items()} if complete else None)
            diagnostics[method]=dict(family_complete=complete,rows=result,adjustment_scope='FULL_FAMILY' if complete else 'TESTED_SUBSET_ONLY')
        outcomes.append(dict(case_id=k,by_method=by)); ledger.append(dict(case_id=k,input_sha256=digest(x),covariate_sha256=digest(covariates[k]),edge_ledger=edges,methods=diagnostics))
    return dict(status='SYNTHETIC_ONLY',config_sha256=expected_sha256,prior_sha256=digest(config['prior']),rows=ledger,outcomes=outcomes,benchmark=evaluate(spec,freeze(spec),outcomes),scientific_validation_authorized=False,external_acquisition_authorized=False,causal_inference_authorized=False)
