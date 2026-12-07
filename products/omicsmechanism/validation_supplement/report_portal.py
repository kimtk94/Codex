"""Static navigation and synthetic validation summary; no external data or inference."""
import argparse
import hashlib
import html
import json
import re
from pathlib import Path
from validation_bridge import analyze

PINS = {
    'integrated_demo': ('970858b0d5923afdc18bce01bbaf6e27d9cacc00a19fc1bd98df2d74aa53b4e6', 14),
    'offline_explorer': ('04de5c820c6ab0c30f610d10d4d273d5a20be3c6cb81e0db36ad3f833078955d', 2),
}
ROOT = Path(__file__).resolve().parent.parent / 'evidence'

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def read(root, rel):
    parts = rel.split('/')
    if any(not re.fullmatch(r'[A-Za-z0-9_.-]+', p) or p in ('.','..') for p in parts):
        raise ValueError('invalid archive path')
    p = root
    for part in parts:
        p = p / part
        if p.is_symlink(): raise ValueError('symlink')
    if not p.is_file(): raise ValueError('missing archive file')
    return p.read_bytes()

def verify_bundle(root, pin, count):
    if root.is_symlink() or not root.is_dir(): raise ValueError('invalid archive root')
    raw = read(root, 'manifest.json')
    if sha(raw) != pin: raise ValueError('pinned manifest mismatch')
    m = json.loads(raw)
    g = m.get('gates', m)
    if g.get('external_ingestion') != 'DENY' or g.get('scientific_validation') != 'HOLD' or g.get('legacy_competitive_calibration',g.get('legacy_calibration')) != 'FAIL':
        raise ValueError('archive gates')
    entries = m['output_sha256']
    if len(entries) != count or not {'report.html','pinned_mrna_report.html'} <= entries.keys(): raise ValueError('archive manifest files')
    for path, digest in entries.items():
        if sha(read(root,path)) != digest: raise ValueError('archive digest mismatch: '+path)
    return len(entries)

def verify_sources(root):
    if root.is_symlink() or not root.is_dir(): raise ValueError('invalid evidence root')
    return {name:verify_bundle(root/name,*pin) for name,pin in PINS.items()}

def render():
    r = analyze()
    if r['gates']['external_ingestion'] != 'DENY' or r['gates']['scientific_validation'] != 'HOLD' or r['gates']['legacy_competitive_calibration'] != 'FAIL': raise ValueError('validation gates')
    e = lambda v: html.escape(str(v),quote=True)
    def table(headers,rows):
        return '<div class="scroll" role="region" tabindex="0" aria-label="Results"><table><thead><tr>'+''.join('<th scope="col">'+e(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+e(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    design = table(['Correction','Units','Allocations','p lower bound','Any rejection feasible','Isolated minimum feasible'],[(k,d['units'],d['allocations'],d['p_lower_bound'],d['any_rejection_possible'],d['isolated_minimum_rejection_possible']) for k,d in r['design'].items()])
    long = table(['Estimand','Correlation'],[(k,'Undefined' if v is None else format(v,'.6g')) for k,v in r['longitudinal']['correlations'].items()])
    pins = table(['Archive','Manifest SHA256'],[(k,v[0]) for k,v in PINS.items()])
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\';style-src \'unsafe-inline\';base-uri \'none\';form-action \'none\'"><title>OmicsMechanism | Research validation portal</title><style>*,*::before,*::after{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui;color:#172533;background:#f4f6f8}main{max-width:960px;margin:auto;padding:16px}section,aside{background:white;border:1px solid #cad4df;border-radius:8px;padding:16px;margin:16px 0;min-width:0}aside{border-left:5px solid #a16207}h1{font-size:26px}h2{font-size:20px}a{color:#075985;text-decoration:underline}a:focus-visible,.scroll:focus-visible{outline:3px solid #0369a1;outline-offset:3px}.scroll{overflow-x:auto;max-width:100%}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:8px;border-bottom:1px solid #cad4df;overflow-wrap:anywhere}code{overflow-wrap:anywhere}li{margin:8px 0}</style></head><body><main><header><h1>OmicsMechanism AI</h1><p>Offline research validation portal</p></header><aside><strong>SYNTHETIC ONLY | SCIENTIFIC HOLD</strong><p>External ingestion DENY. Legacy competitive calibration FAIL. Business validation HOLD. No deployment, clinical or causal authorization.</p></aside><section><h2>Archived analysis and network</h2><ul><li><a href="integrated_demo/report.html">V1–V4 integrated synthetic analysis</a> — independent DEG and matched single-timepoint fixtures.</li><li><a href="offline_explorer/report.html">Offline signed network explorer</a> — 12 panels, 36 edges; not measured regulator activity. Mobile clipping and keyboard/pointer interaction are not certified.</li><li><a href="validation_supplement_integration_2026-12-07.json">Validation supplement execution evidence</a> — isolated synthetic tests, not full product regression.</li></ul><p>The archived reports remain unchanged. Each uses its original fixture and provenance.</p></section><section id="validation"><h2>Experimental design feasibility</h2><p>Separate built-in synthetic fixture: 8 pairs and 40 hypotheses. Bounds are not observed p-values.</p>'+design+'<h2>Longitudinal descriptive association</h2><p>Separate built-in score fixture: 6 subjects, 3 visits, 18 observations. No statistical or causal inference.</p>'+long+'</section><section><h2>Evidence and limitations</h2>'+pins+'<ul>'+''.join('<li>'+e(x)+'</li>' for x in r['limitations'])+'</ul><p>Link integrity is checked at build time. This does not certify visual accessibility or scientific validity.</p></section></main></body></html>\n').encode('utf-8')

def run(root, name):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.html',name): raise ValueError('invalid output name')
    verify_sources(root)
    # The execution evidence must be present for the link; no arbitrary input path.
    if not read(root,'validation_supplement_integration_2026-12-07.json'): raise ValueError('empty evidence')
    data = render()
    with (root/name).open('xb') as f: f.write(data)
    return sha(data)

if __name__ == '__main__':
    p=argparse.ArgumentParser(allow_abbrev=False); p.add_argument('--name',required=True); a=p.parse_args()
    try: print(run(ROOT,a.name))
    except (ValueError,OSError,KeyError,TypeError) as exc: p.exit(2,'ERROR: '+str(exc)+'\n')
