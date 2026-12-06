"""Offline synthetic mask-to-ORA integration; no external input or authorization."""
import math
import engine
from deseq2_mask_prototype import audit


def _calculate(rows, ids, sets, *, comparison, background, correction_family):
    """Internal numerical integration for project-authored synthetic fixtures only."""
    a = audit(rows, ids, data_class='synthetic',
              method='unshrunk_wald_z_two_sided_zero_null_bh',
              contrast=('KD', 'SCR'), alpha=.05, min_abs_fc=.36,
              comparison=comparison, background=background,
              correction_family=correction_family)
    universe, selected = set(a['ora_universe']), set(a['selected'])
    by_id = {r['gene_id']: r for r in a['rows']}
    engine.require(selected <= universe, 'selected outside universe')
    engine.require(isinstance(sets, dict) and bool(sets), 'empty gene sets')
    output = []
    for direction in ('all', 'up', 'down'):
        query = {g for g in selected if direction == 'all' or
                 (by_id[g]['log2fc'] > 0) == (direction == 'up')}
        for name, members in sorted(sets.items()):
            members = engine.unique_ids(members)
            mapped = universe & members
            hits = query & mapped
            output.append(dict(direction=direction, pathway=name,
                universe_size=len(universe), selected_size=len(query),
                pathway_size=len(mapped), overlap=len(hits),
                unmapped_members=len(members - mapped), hit_ids=sorted(hits),
                log_pvalue=engine.hypergeom_log_tail(len(universe), len(mapped), len(query), len(hits))))
    families = [list(range(len(output)))] if correction_family == 'joint_directions' else [
        [i for i, r in enumerate(output) if r['direction'] == d] for d in ('all', 'up', 'down')]
    for family in families:
        q = engine.bh_log([output[i]['log_pvalue'] for i in family])
        for i, logq in zip(family, q):
            r = output[i]
            r.update(log_padj=logq, pvalue=math.exp(r['log_pvalue']), padj=math.exp(logq))
            r.update(pvalue_underflow=r['pvalue'] == 0, padj_underflow=r['padj'] == 0)
    return dict(status='SYNTHETIC_ONLY', scientific_validation='HOLD',
                authorization='NOT_AUTHORIZED', policy=a['policy'], masks=a, results=output)


def demo(comparison='strict', background='bh_family', correction_family='joint_directions'):
    """Fixed built-in fixture: no file paths or caller gene sets accepted."""
    ids = [f'ENSG{i:011d}' for i in range(1, 13)]
    z = [5, -4, 3, -2.9, 1, -1, .2, -.2, 2, -3, None, 4]
    effects = [.36, -1, 1, -.8, .2, -.2, .1, -.1, .6, -.7, None, 1]
    reasons = ['tested'] * 8 + ['independent_filter'] * 2 + ['all_zero', 'cooks_outlier']
    p = [math.erfc(abs(v)/math.sqrt(2)) for v in z[:10]]
    q = engine.bh(p[:8])
    rows = [dict(gene_id=g, base_mean=0 if i == 10 else 10, log2fc=effects[i],
                 statistic=z[i], pvalue=p[i] if i < 10 else None,
                 padj=q[i] if i < 8 else None, reason=reasons[i]) for i,g in enumerate(ids)]
    sets = {'A': ids[:3]+ids[8:9], 'B': ids[1:5], 'C': ids[5:10],
            'outside': [ids[10], ids[11]], 'unmapped': ['ENSG00000099999']}
    return _calculate(rows, ids, sets, comparison=comparison, background=background,
                      correction_family=correction_family)
