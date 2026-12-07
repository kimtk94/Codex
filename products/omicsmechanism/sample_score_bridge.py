"""Synthetic sample-level score bridge; exact assignment test, not scientific approval."""
from benchmark_lineage import need
from frozen_benchmark import freeze, evaluate, digest
from score_provenance import prepare
from input_preflight import sample_preflight
from stable_prototypes import exact_family

VERSION='sample-score-v1'


def pin(config, metadata):
    h=prepare(config)
    spec=config['benchmark']; lineage={r['case_id']:r for r in spec['holdout']}
    need(type(metadata) is dict and set(metadata)==set(lineage),'metadata roster')
    need(spec['domain']=='bulk' and len(spec['universe'])<=32,'bulk family cap')
    for k,m in metadata.items():
        need(type(m) is dict and type(m.get('genes')) is list and type(m.get('samples')) is list,'metadata schema')
        n,g=len(m['samples']),len(m['genes'])
        need(4<=n<=24 and 1<=g<=10000,'dimensions')
        gate=sample_preflight(m,[[0]*n for _ in range(g)])
        need(m['namespace']=='HGNC_symbol' and m['numerator']=='T' and m['denominator']=='C','namespace or orientation')
        need(gate['allocations']<=50000 and gate['allocations']*n*len(spec['universe'])<=2000000,'work cap')
        if k in config['gene_universes']:need(m['genes']==config['gene_universes'][k],'gene order mismatch')
        a=lineage[k]
        need({s['id'] for s in m['samples']}==set(a['sample_ids']),'sample lineage mismatch')
        need({s['subject'] for s in m['samples']}==set(a['unit_ids']),'unit lineage mismatch')
        need({s['id'] for s in m['samples'] if s['group']=='C'}==set(a['control_sample_ids']),'control lineage mismatch')
    return digest(dict(version=VERSION,score_config_sha256=h,metadata=metadata,adjustment='BY'))


def run(config, metadata, expected_sha256, inputs):
    need(pin(config,metadata)==expected_sha256,'frozen metadata mismatch')
    spec=config['benchmark']; need(type(inputs) is dict and set(inputs)<=set(metadata),'unexpected case')
    rows=[]; outcomes=[]; regs=config['prior']['regulons']
    for r in spec['roster']:
        k=r['case_id']
        if k not in inputs:continue
        m=metadata[k]; x=inputs[k]; target=r['target']
        need(type(x) is dict and set(x)=={'gene_ids','sample_ids','expression'},'matrix schema')
        need(x['gene_ids']==m['genes'] and x['sample_ids']==[s['id'] for s in m['samples']],'matrix axis mismatch')
        sample_preflight(m,x['expression'])
        maps={method:{} for method in spec['methods']}; edges={}
        for reg,prior in sorted(regs.items()):
            excluded=[e for e in prior if e['gene'] in {reg,target}]
            eligible=[e for e in prior if e['gene'] not in {reg,target}]
            mapped=[e for e in eligible if e['gene'] in m['genes']]
            cov=len(mapped)/len(eligible) if eligible else 0.
            if len(mapped)>=2 and cov>=.5:
                maps['signed_mean'][reg]={e['gene']:e['sign'] for e in mapped}
                maps['unsigned_mean'][reg]={e['gene']:1 for e in mapped}
            if reg in m['genes']:maps['self_expression'][reg]={reg:1}
            edges[reg]=dict(excluded=sorted(e['edge_id'] for e in excluded),mapped=sorted(e['edge_id'] for e in mapped),coverage=cov)
        by={}; diagnostics={}
        for method, family in maps.items():
            z=exact_family(m,x['expression'],family) if family else None
            effects={v['regulator']:v['effect'] for v in z['rows']} if z else {}
            complete=set(effects)==set(spec['universe'])
            # Never pass subset-adjusted q-values as a full frozen null family.
            by[method]=effects if r['role']=='perturbation' else ({v['regulator']:v['by'] for v in z['rows']} if complete else None)
            diagnostics[method]=dict(family_complete=complete,exact=z,adjustment_scope='FULL_FAMILY' if complete else 'TESTED_SUBSET_ONLY')
        outcomes.append(dict(case_id=k,by_method=by))
        rows.append(dict(case_id=k,input_sha256=digest(x),edge_ledger=edges,methods=diagnostics))
    return dict(status='SYNTHETIC_ONLY',config_sha256=expected_sha256,prior_sha256=digest(config['prior']),rows=rows,outcomes=outcomes,benchmark=evaluate(spec,freeze(spec),outcomes),scientific_validation_authorized=False,external_acquisition_authorized=False,causal_inference_authorized=False)
