"""Offline synthetic report supplement; never authorizes external data or inference."""
import argparse
import hashlib
import html
import json
from pathlib import Path
from design_gate import gate
from longitudinal_contract import summarize

VERSION = '0.1.0'
GATES = {'external_ingestion': 'DENY', 'scientific_validation': 'HOLD',
         'business_validation': 'HOLD', 'deployment': 'NOT_PERFORMED',
         'legacy_competitive_calibration': 'FAIL'}

def canonical(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False, indent=2)+'\n').encode()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def fixture():
    samples = [dict(id=f'{i}-{g}', unit=str(i), group=g, guide='aggregated')
               for i in range(8) for g in ('C', 'T')]
    visits = ['T0', 'T1', 'T2']
    microbe = [dict(subject=str(i), visit=v, value=float(5*i+j+(i+1)*j))
               for i in range(6) for j,v in enumerate(visits)]
    host = [dict(subject=r['subject'], visit=r['visit'],
                 value=r['value']-10*int(r['subject'])) for r in microbe]
    return dict(samples=samples, visits=visits, host=host, microbe=microbe,
                family=[f'R{i}' for i in range(40)])

def analyze():
    f=fixture()
    d={m:gate(f['samples'],'paired',f['family'],m,'synthetic_randomized')
       for m in ('BH','BY','Holm')}
    longitudinal=summarize(f['host'],f['microbe'],f['visits'])
    if any(x['scientific_significance_authorized'] is not False for x in d.values()):
        raise ValueError('unexpected authorization')
    if any(longitudinal[k] is not False for k in ('association_inference_authorized','causal_inference_authorized')):
        raise ValueError('unexpected longitudinal authorization')
    return {'status':'SYNTHETIC_DESCRIPTIVE_ONLY','gates':dict(GATES),
            'design':d,'longitudinal':longitudinal,
            'limitations':['Synthetic fixtures only; assignment declaration is not verified provenance.',
             'Exact sign-flip requires appropriate symmetry or randomized assignment; mean zero alone is insufficient.',
             'Depth and zero replacement may distort relative microbiome inference; reference is not absolute abundance.',
             'Within and between association are distinct; time-varying confounding remains possible.',
             'No external asset, biological significance, clinical or causal authorization.']}

def render(result):
    esc=lambda v:html.escape(str(v),quote=True)
    def table(headers, rows):
        return '<div class="scroll" tabindex="0" role="region" aria-label="Result table"><table><thead><tr>'+''.join('<th scope="col">'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\';base-uri \'none\';form-action \'none\'"><title>OmicsMechanism validation supplement</title><style>body{font:16px/1.5 system-ui;margin:0;color:#172533;background:#f4f6f8}main{max-width:920px;margin:auto;padding:16px}section{background:white;padding:16px;margin:16px 0;border:1px solid #cad4df;border-radius:8px}h1{font-size:26px}h2{font-size:20px}.scroll{overflow-x:auto;max-width:100%}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:8px;border-bottom:1px solid #cad4df;overflow-wrap:anywhere}aside{border-left:4px solid #a16207;background:#fff3d6;padding:12px}</style></head><body><main><h1>OmicsMechanism | Validation supplement</h1><aside><strong>SYNTHETIC ONLY — SCIENTIFIC HOLD</strong><p>Legacy competitive calibration FAIL. No biological significance or causal claim.</p></aside><section><h2>Design and family resolution</h2>'+table(['Correction','Units','Allocations','p lower bound','Any rejection possible','Isolated minimum possible'],[(m,d['units'],d['allocations'],d['p_lower_bound'],d['any_rejection_possible'],d['isolated_minimum_rejection_possible']) for m,d in result['design'].items()])+'<p>These are feasibility bounds, not observed p-values.</p></section><section><h2>Matched longitudinal descriptive association</h2>'+table(['Estimand','Correlation'],[(k, 'Undefined' if v is None else format(v,'.6g')) for k,v in result['longitudinal']['correlations'].items()])+'</section><section><h2>Evidence and limitations</h2>'+table(['Gate','Status'],sorted(result['gates'].items()))+'<ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul></section></main></body></html>\n').encode()

def run(output):
    root=Path(output); root.mkdir(parents=True,exist_ok=False)
    result=analyze()
    files={'inputs.json':canonical(fixture()),'results.json':canonical(result),'report.html':render(result)}
    for name,data in files.items():
        with (root/name).open('xb') as f:f.write(data)
    here=Path(__file__).parent
    manifest={'version':VERSION,'status':'TECHNICAL_PASS_ONLY','gates':dict(GATES),
              'output_sha256':{k:digest(v) for k,v in files.items()},
              'implementation_sha256':{k:digest((here/k).read_bytes()) for k in ('validation_bridge.py','design_gate.py','longitudinal_contract.py')}}
    with (root/'manifest.json').open('xb') as f:f.write(canonical(manifest))
    return manifest

def verify(root, expected):
    root=Path(root)
    if root.is_symlink() or not root.is_dir():raise ValueError('invalid directory')
    paths=list(root.iterdir())
    if any(p.is_symlink() or not p.is_file() for p in paths) or {p.name for p in paths}!={'inputs.json','results.json','report.html','manifest.json'}:raise ValueError('unexpected files')
    raw=(root/'manifest.json').read_bytes()
    if digest(raw)!=expected:raise ValueError('manifest digest mismatch')
    m=json.loads(raw)
    if m['gates']!=GATES or m['status']!='TECHNICAL_PASS_ONLY' or set(m['output_sha256'])!={'inputs.json','results.json','report.html'}:raise ValueError('invalid gates or manifest')
    for name,sha in m['output_sha256'].items():
        if digest((root/name).read_bytes())!=sha:raise ValueError('output digest mismatch')
    return m

if __name__=='__main__':
    p=argparse.ArgumentParser(allow_abbrev=False);p.add_argument('--output',required=True);a=p.parse_args();run(a.output)
