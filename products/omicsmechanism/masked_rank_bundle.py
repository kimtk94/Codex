"""Fixed synthetic ORA/rank integration, no external inputs or authorization."""
import argparse
import math
from pathlib import Path
import engine
import deseq2_mask_prototype as mask
import masked_ora_demo as ora
import rank_block
import rank_prototype

MODULES = (engine, mask, ora, rank_block, rank_prototype)


def demo(scenario):
    engine.require(scenario in ('unique', 'ties'), 'unknown synthetic scenario')
    baseline = ora.demo()
    rows = baseline['masks']['rows']
    ids = [r['gene_id'] for r in rows]
    sets = {'A': ids[:3]+ids[8:9], 'B': ids[1:5], 'C': ids[5:10],
            'outside': [ids[10], ids[11]], 'unmapped': ['ENSG00000099999']}
    if scenario == 'ties':
        # Two equal ranked values, one in the BH family and one filtered.
        rows[8]['statistic'] = rows[4]['statistic']
        rows[8]['pvalue'] = math.erfc(abs(rows[8]['statistic'])/math.sqrt(2))
    a = ora._calculate(rows, ids, sets, comparison='strict', background='bh_family',
                       correction_family='joint_directions')
    eligible = set(a['masks']['rank_eligible'])
    stats = {r['gene_id']: r['statistic'] for r in a['masks']['rows'] if r['gene_id'] in eligible}
    block = rank_block.evaluate(stats, sets)
    legacy = (rank_prototype.prerank(stats, sets) if scenario == 'unique' else
              {'status': 'NOT_TESTED', 'reason': 'tied_ranks', 'method': 'weighted_prerank_gene_set_null'})
    return {'scenario': scenario, 'status': 'SYNTHETIC_ONLY', 'scientific_validation': 'HOLD',
            'external_ingestion': 'DENY', 'legacy_regulator_calibration': 'FAIL',
            'inputs': {'rows': rows, 'declared_ids': ids, 'gene_sets': sets}, 'ora': a,
            'ranking': stats, 'tie_block': block, 'legacy_rank': legacy,
            'limitations': ['Distinct test families; never choose minimum p/q across methods.',
                            'Uniform gene-set null; no biological replicate inference or Broad pooled NES FDR.']}


def run(output):
    files = {s+'.json': engine.canonical(demo(s)).encode() for s in ('unique','ties')}
    m = {'status': 'SYNTHETIC_ONLY', 'scientific_validation': 'HOLD', 'external_ingestion': 'DENY',
         'output_sha256': {k:engine.sha(v) for k,v in files.items()},
         'implementation_sha256': {Path(x.__file__).name:engine.sha(Path(x.__file__).read_bytes()) for x in MODULES},
         'runner_sha256': engine.sha(Path(__file__).read_bytes())}
    root = Path(output); root.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        with (root/name).open('xb') as f: f.write(data)
    with (root/'manifest.json').open('xb') as f: f.write(engine.canonical(m).encode())
    return m


def verify(root, trusted_sha):
    root = Path(root); raw = (root/'manifest.json').read_bytes()
    engine.require(engine.sha(raw) == trusted_sha, 'manifest digest mismatch')
    m = engine.json_object(raw)
    engine.require(set(m['output_sha256']) == {'unique.json','ties.json'}, 'unexpected file inventory')
    engine.require({p.name for p in root.iterdir()} == {'unique.json','ties.json','manifest.json'}, 'extra or missing file')
    for name, digest in m['output_sha256'].items():
        engine.require(engine.sha((root/name).read_bytes()) == digest, 'output digest mismatch')
    return m

if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('--output',required=True)
    args=p.parse_args()
    run(args.output)
