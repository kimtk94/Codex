"""Verify the pinned, synthetic offline report against its original bundle."""
import hashlib
import json
from pathlib import Path
import sys
from bs4 import BeautifulSoup

PIN = 'a1a81059557f65a5775f21634131cae03f0b0737265daf9e79957c54bd3f6eda'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def require(ok, label):
    if not ok:
        raise ValueError(label)


def fmt(x):
    return 'N/A' if x is None else format(x, '.8g') if isinstance(x, float) else str(x)


def audit(report, bundle):
    raw = (bundle / 'manifest.json').read_bytes()
    require(digest(raw) == PIN, 'manifest digest mismatch')
    manifest = json.loads(raw)
    require(set(manifest['output_sha256']) == {'unique.json', 'ties.json'}, 'unexpected inventory')
    expected = {}
    for name, sha in manifest['output_sha256'].items():
        data = (bundle / name).read_bytes()
        require(digest(data) == sha, 'bundle digest mismatch: '+name)
        a = json.loads(data)
        s = a['scenario']
        require(a['status'] == 'SYNTHETIC_ONLY' and a['scientific_validation'] == 'HOLD' and a['external_ingestion'] == 'DENY', 'unsafe source state')
        expected[s+' ORA'] = [[r[k] for k in ('direction','pathway','universe_size','selected_size','pathway_size','overlap','pvalue','padj')] for r in a['ora']['results']]
        expected[s+' tie-block'] = [[r.get(k) for k in ('pathway','mapped_members','es','absolute_es','p_two_sided','bh_q','status','reason')] for r in a['tie_block']['rows']]
        if s == 'unique':
            expected[s+' weighted prerank'] = [[r.get(k) for k in ('pathway','es','nes','pvalue','bh_q','status','reason')] for r in a['legacy_rank']['rows']]
        m = a['ora']['masks']
        expected[s+' input'] = [[r[k] for k in ('gene_id','statistic','pvalue','padj','reason')]+[r['gene_id'] in m[k] for k in ('rank_eligible','bh_family','selected')] for r in m['rows']]
    doc = BeautifulSoup(report, 'html.parser')
    ids = [x['id'] for x in doc.find_all(id=True)]
    require(len(ids) == len(set(ids)), 'duplicate IDs')
    require(not doc.find_all(['script','iframe','object','embed','form','link','base','img','audio','video','source']), 'unexpected active or external element')
    require(not any(k.startswith('on') or k in ('src','srcset','action','formaction') for t in doc.find_all(True) for k in t.attrs), 'unexpected active or external attribute')
    require(all(x.get('href','').startswith('#') and x['href'][1:] in ids for x in doc.find_all('a')), 'invalid navigation target')
    csp = doc.find('meta', attrs={'http-equiv':'Content-Security-Policy'})
    require(csp and csp.get('content') == "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'", 'CSP mismatch')
    require(doc.find('meta',attrs={'name':'viewport'}), 'viewport missing')
    body = doc.get_text(' ', strip=True)
    require(all(t in body for t in ('SYNTHETIC ONLY','SCIENTIFIC HOLD','EXTERNAL INGESTION DENY','Legacy regulator calibration FAIL',PIN)), 'required warning or pin missing')
    tables = {}
    for t in doc.find_all('table'):
        name = t.caption.get_text(strip=True)
        require(name not in tables, 'duplicate table')
        require(t.parent.get('tabindex') == '0' and t.parent.get('role') == 'region' and t.parent.get('aria-label') == name, 'scroll region missing semantics')
        require(all(x.get('scope') == 'col' for x in t.find_all('th')), 'column header scope missing')
        tables[name] = [[x.get_text(strip=True) for x in tr.find_all('td')] for tr in t.find_all('tr') if tr.find('td')]
    require(set(tables) == set(expected), 'table inventory mismatch')
    for name, rows in expected.items():
        require(tables[name] == [[fmt(x) for x in row] for row in rows], 'table value mismatch: '+name)
    return {'tables':len(tables),'rows':sum(map(len,expected.values())), 'cells':sum(len(row) for rows in expected.values() for row in rows), 'navigation_links':len(doc.find_all('a')), 'scroll_regions':len(tables), 'details':len(doc.find_all('details')), 'report_sha256':digest(report), 'manifest_sha256':PIN}


if __name__ == '__main__':
    path, bundle = map(Path, sys.argv[1:])
    raw = path.read_bytes()
    result = audit(raw, bundle)
    negative = [(b'0.28571429',b'0.99999999'),(b'href="#ties"',b'href="#absent"'),(b'SCIENTIFIC HOLD',b'SCIENTIFIC PASS'),(b'</body>',b'<script>alert(1)</script></body>')]
    for old,new in negative:
        require(old in raw, 'mutation target absent')
        try:
            audit(raw.replace(old,new,1),bundle)
        except ValueError:
            continue
        raise AssertionError('mutation accepted')
    result['negative_mutations_rejected'] = len(negative)
    print(json.dumps(result,indent=2))
