"""Exhaustive synthetic sharp-null allocation audit; write only to scratch cwd."""
import json, random, platform
from itertools import combinations
from pathlib import Path
from statsmodels.stats.multitest import multipletests
import statsmodels
from test_sample_score_bridge import fixture
from covariate_score_bridge import pin, run
from sample_score_bridge import pin as raw_pin, run as raw_run

SEED=2026120707
METHODS=['signed_mean','unsigned_mean','self_expression']

def main():
    rng=random.Random(SEED)
    config,metadata,inputs=fixture()
    config['prior']['regulons']['C']=[dict(gene='X',sign=1,edge_id='C:new1'),dict(gene='Y',sign=-1,edge_id='C:new2')]
    k='case3';n=10;sample_ids=[k+'s'+str(i) for i in range(n)];units=[k+'u'+str(i) for i in range(n)]
    lineage=next(r for r in config['benchmark']['holdout'] if r['case_id']==k)
    lineage.update(sample_ids=sample_ids,unit_ids=units)
    m=metadata[k];m['samples']=[dict(id=s,subject=u,group='C') for s,u in zip(sample_ids,units)]
    covariates={key:dict(name='baseline',timing='pre_treatment_declared',sample_ids=[s['id'] for s in v['samples']],values=list(range(len(v['samples'])))) for key,v in metadata.items()}
    c=covariates[k]['values']; common=[rng.randrange(-8,9) for _ in range(n)]
    expression=[[3*v+common[i]+rng.randrange(-5,6) for i,v in enumerate(c)] for g in m['genes']]
    x={k:dict(gene_ids=m['genes'][:],sample_ids=sample_ids[:],expression=expression)}
    rows=[];max_error=0.;comparisons=0
    for treated in combinations(range(n),5):
        for i,s in enumerate(m['samples']):s['group']='T' if i in treated else 'C'
        lineage['control_sample_ids']=[s['id'] for s in m['samples'] if s['group']=='C']
        adj=run(config,metadata,covariates,pin(config,metadata,covariates),x)
        raw=raw_run(config,metadata,raw_pin(config,metadata),x)
        record={'treated':list(treated)}
        for label,result in [('adjusted',adj),('unadjusted',raw)]:
            assert result['scientific_validation_authorized'] is False
            record[label]={}
            for method in METHODS:
                diag=result['rows'][0]['methods'][method]
                assert diag['family_complete']
                rs=diag['rows'] if label=='adjusted' else {r['regulator']:r for r in diag['exact']['rows']}
                order=config['benchmark']['universe'];p=[rs[g]['p'] for g in order];q=[rs[g]['by'] for g in order]
                oracle=multipletests(p,method='fdr_by')[1]
                err=max(abs(float(a)-b) for a,b in zip(oracle,q));max_error=max(max_error,err);comparisons+=len(q)
                assert err<=1e-12
                assert result['outcomes'][0]['by_method'][method]==dict(zip(order,q))
                record[label][method]={'p':p,'by':q}
        rows.append(record)
    summary={label:{method:{'any_by_le_005':sum(any(q<=.05 for q in row[label][method]['by']) for row in rows),'marginal_p_le_005':[sum(row[label][method]['p'][i]<=.05 for row in rows) for i in range(3)]} for method in METHODS} for label in ('adjusted','unadjusted')}
    report=dict(scope='One fixed synthetic outcome matrix under sharp null; exhaustive conditional randomization, not independent population calibration',seed=SEED,n=n,allocations=len(rows),regulators=config['benchmark']['universe'],methods=METHODS,expression=expression,covariate=c,comparisons=comparisons,max_by_abs_error=max_error,summary=summary,rows=rows,python=platform.python_version(),statsmodels=statsmodels.__version__,scientific_validation_authorized=False)
    Path('fixed_assignment_audit.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k!='rows'},indent=2))

if __name__=='__main__':main()
