"""Synthetic-only DESeq2 Wald/BH mask audit; no ingestion authorization."""
import math
import re

ID = re.compile(r'ENSG[0-9]{11}\Z')
FIELDS = {'gene_id', 'base_mean', 'log2fc', 'statistic', 'pvalue', 'padj', 'reason'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def probability(x):
    return finite(x) and 0 < x <= 1


def audit(rows, declared_ids, *, data_class, method, contrast, alpha, min_abs_fc,
          comparison, background, correction_family):
    require(data_class == 'synthetic', 'synthetic-only prototype')
    require(method == 'unshrunk_wald_z_two_sided_zero_null_bh', 'unsupported statistical method')
    require(isinstance(contrast, tuple) and len(contrast) == 2 and
            all(isinstance(x, str) and x.strip() == x and x for x in contrast) and
            contrast[0] != contrast[1], 'explicit contrast required')
    require(probability(alpha) and finite(min_abs_fc) and min_abs_fc >= 0, 'invalid thresholds')
    require(comparison in ('strict', 'inclusive'), 'explicit threshold operators required')
    require(background in ('bh_family', 'rank_eligible'), 'explicit background policy required')
    require(correction_family in ('joint_directions', 'per_direction'), 'explicit ORA correction family required')
    require(isinstance(declared_ids, list) and 0 < len(declared_ids) <= 100000 and
            all(isinstance(g, str) and ID.fullmatch(g) for g in declared_ids), 'invalid declared IDs')
    require(len(set(declared_ids)) == len(declared_ids), 'duplicate declared ID')
    require(isinstance(rows, list) and len(rows) == len(declared_ids), 'incomplete rows')
    by_id = {}
    ranked, family, selected = [], [], []
    excluded = {}
    for r in rows:
        require(isinstance(r, dict) and set(r) == FIELDS, 'invalid row schema')
        g, mean, lfc, z, p, q, reason = (r[k] for k in ('gene_id', 'base_mean', 'log2fc', 'statistic', 'pvalue', 'padj', 'reason'))
        require(isinstance(g, str) and ID.fullmatch(g) and g not in by_id, 'invalid or duplicate gene ID')
        require(finite(mean) and mean >= 0, 'invalid base mean')
        by_id[g] = dict(r)
        if reason == 'all_zero':
            require(mean == 0 and all(x is None for x in (lfc, z, p, q)), 'invalid all-zero row')
            excluded[g] = reason
            continue
        require(mean > 0, 'nonzero reason requires positive mean')
        if reason == 'cooks_outlier':
            require(p is None and q is None and ((lfc is None and z is None) or
                    (finite(lfc) and finite(z))), 'invalid outlier row')
            excluded[g] = reason
            continue
        require(reason in ('tested', 'independent_filter'), 'unsupported or missing reason')
        require(finite(lfc) and finite(z) and probability(p), 'invalid Wald row')
        require((lfc > 0, lfc < 0) == (z > 0, z < 0), 'direction mismatch')
        expected = math.erfc(abs(z) / math.sqrt(2))
        require(expected >= 1e-300 and math.isclose(p, expected, rel_tol=1e-7, abs_tol=0), 'p mismatch or unsupported extreme tail')
        ranked.append(g)
        if reason == 'independent_filter':
            require(q is None, 'filtered row must have missing q')
            continue
        require(probability(q), 'tested row requires q')
        family.append(g)
        if lfc != 0 and ((q < alpha and abs(lfc) > min_abs_fc) if comparison == 'strict' else
                         (q <= alpha and abs(lfc) >= min_abs_fc)):
            selected.append(g)
    require(set(by_id) == set(declared_ids), 'declared universe mismatch')
    require(family and ranked, 'empty analyzable universe')
    ordered = sorted(family, key=lambda g: (by_id[g]['pvalue'], g))
    running = 1.0
    for i in range(len(ordered) - 1, -1, -1):
        g = ordered[i]
        running = min(running, by_id[g]['pvalue'] * len(ordered) / (i + 1))
        require(math.isclose(by_id[g]['padj'], running, rel_tol=1e-7, abs_tol=0), 'filtered BH mismatch')
    universe = family if background == 'bh_family' else ranked
    return dict(status='SYNTHETIC_CONTRACT_PASS', authorization='NOT_AUTHORIZED',
                upstream_completeness='NOT_AUTHENTICATED', rows=[by_id[g] for g in sorted(by_id)],
                rank_eligible=sorted(ranked), bh_family=sorted(family), selected=sorted(selected),
                rank_excluded=excluded, ora_universe=sorted(universe),
                policy=dict(method=method, contrast=list(contrast), alpha=alpha, min_abs_fc=min_abs_fc,
                            comparison=comparison, background=background, correction_family=correction_family))
