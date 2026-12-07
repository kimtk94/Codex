"""Synthetic score generation with frozen prior and leave-target-out provenance.
Descriptive means only; no calibrated p/q-values, causal or acquisition authorization.
"""
import math
from benchmark_lineage import need, ident, id_list
from benchmark_metrics import finite
from frozen_benchmark import freeze, evaluate, digest

METHODS=['signed_mean','unsigned_mean','self_expression']
VERSION='synthetic-score-v1'


def prepare(config):
    need(type(config) is dict and set(config)=={'benchmark','prior','gene_universes','statistic_type','contrast_orientation'},'config schema')
    spec=config['benchmark']; freeze(spec)
    need(spec['methods']==METHODS and spec['primary']=='signed_mean','method registry')
    need(config['statistic_type']=='synthetic_signed_statistic' and config['contrast_orientation']=='treated_minus_control','statistic/orientation')
    prior=config['prior']
    need(type(prior) is dict and set(prior)=={'source','version','data_class','regulons'},'prior schema')
    need(prior['source']=='PROJECT_AUTHORED_FIXTURE' and prior['data_class']=='synthetic' and ident(prior['version']),'synthetic prior only')
    regs=prior['regulons'];need(type(regs) is dict and set(regs)==set(spec['universe']),'prior universe mismatch')
    edge_ids=set()
    for reg,edges in regs.items():
        need(type(edges) is list and len(edges)<=1000,'edge cap')
        seen=set()
        for edge in edges:
            need(type(edge) is dict and set(edge)=={'gene','sign','edge_id'},'edge schema')
            g,s,e=edge['gene'],edge['sign'],edge['edge_id']
            need(ident(g) and g not in seen and type(s) is int and s in (-1,1) and ident(e) and e not in edge_ids,'duplicate/conflicting edge or invalid sign')
            seen.add(g);edge_ids.add(e)
    positive={r['case_id'] for r in spec['roster'] if r['role']=='perturbation'}
    gu=config['gene_universes'];need(type(gu) is dict and set(gu)==positive,'gene universe roster')
    for genes in gu.values():id_list(genes)
    return digest({'version':VERSION,'config':config,'min_size':2,'min_coverage':.5})


def run(config, expected_sha256, inputs):
    need(prepare(config)==expected_sha256,'frozen score config mismatch')
    spec=config['benchmark']; regs=config['prior']['regulons']; roster={r['case_id']:r for r in spec['roster']}
    need(type(inputs) is dict and set(inputs)<=set(config['gene_universes']),'unexpected input case')
    outcomes=[]; ledger=[]
    for case_id,stats in sorted(inputs.items()):
        need(type(stats) is dict and set(stats)==set(config['gene_universes'][case_id]),'incomplete or unexpected statistics')
        need(all(finite(x) and abs(x)<=1e100 for x in stats.values()),'invalid statistic')
        target=roster[case_id]['target']; by={m:{} for m in METHODS}; rows=[]
        for reg,edges in sorted(regs.items()):
            excluded=[e for e in edges if e['gene'] in {reg,target}]
            eligible=[e for e in edges if e['gene'] not in {reg,target}]
            mapped=[e for e in eligible if e['gene'] in stats]
            coverage=len(mapped)/len(eligible) if eligible else 0.
            ok=len(mapped)>=2 and coverage>=.5
            if ok:
                by['signed_mean'][reg]=math.fsum(e['sign']*stats[e['gene']] for e in mapped)/len(mapped)
                by['unsigned_mean'][reg]=math.fsum(stats[e['gene']] for e in mapped)/len(mapped)
            if reg in stats:by['self_expression'][reg]=stats[reg]
            rows.append(dict(regulator=reg,excluded_edge_ids=sorted(e['edge_id'] for e in excluded),mapped_edge_ids=sorted(e['edge_id'] for e in mapped),missing_edge_ids=sorted(e['edge_id'] for e in eligible if e['gene'] not in stats),coverage=coverage,status='SCORED' if ok else 'NOT_SCORED'))
        outcomes.append(dict(case_id=case_id,by_method=by))
        ledger.append(dict(case_id=case_id,perturbed_gene=target,input_sha256=digest(stats),mechanism_input_sha256=digest({k:v for k,v in stats.items() if k!=target}),prior_sha256=digest(config['prior']),edge_ledger=rows,scores_sha256=digest(by)))
    result=evaluate(spec,freeze(spec),outcomes)
    return dict(status='SYNTHETIC_DESCRIPTIVE_ONLY',version=VERSION,config_sha256=expected_sha256,prior_sha256=digest(config['prior']),input_sha256=digest(inputs),ledger=ledger,outcomes=outcomes,benchmark=result,null_inference='NOT_COMPUTED_UNCALIBRATED',scientific_validation_authorized=False,causal_inference_authorized=False,external_acquisition_authorized=False)
