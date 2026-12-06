import copy
import math
import unittest
from deseq2_mask_prototype import audit


def gene(i): return f'ENSG{i:011d}'


def fixture():
    rows = []
    for i, z, lfc, reason in [(1, 3., .36, 'tested'), (2, -2., -.5, 'tested'),
                               (3, 1., .2, 'independent_filter'), (4, None, None, 'all_zero'),
                               (5, 4., 1., 'cooks_outlier')]:
        p = math.erfc(abs(z)/math.sqrt(2)) if reason in ('tested', 'independent_filter') else None
        q = (2*p if i == 1 else p) if reason == 'tested' else None
        rows.append(dict(gene_id=gene(i), base_mean=0 if i == 4 else 10, log2fc=lfc,
                         statistic=z, pvalue=p, padj=q, reason=reason))
    return rows


class ContractTests(unittest.TestCase):
    def run_audit(self, rows=None, ids=None, **kw):
        opts = dict(data_class='synthetic', method='unshrunk_wald_z_two_sided_zero_null_bh',
                    contrast=('KD', 'SCR'), alpha=.05, min_abs_fc=.36, comparison='strict',
                    background='bh_family', correction_family='joint_directions')
        return audit(fixture() if rows is None else rows,
                     [gene(i) for i in range(1, 6)] if ids is None else ids, **(opts | kw))

    def test_masks(self):
        a = self.run_audit()
        self.assertEqual(a['rank_eligible'], [gene(i) for i in (1, 2, 3)])
        self.assertEqual(a['bh_family'], [gene(1), gene(2)])
        self.assertEqual(a['rank_excluded'], {gene(4): 'all_zero', gene(5): 'cooks_outlier'})
        self.assertIsNone(a['rows'][2]['padj'])
        self.assertEqual(a['authorization'], 'NOT_AUTHORIZED')

    def test_strict_inclusive(self):
        self.assertEqual(self.run_audit()['selected'], [gene(2)])
        self.assertEqual(self.run_audit(comparison='inclusive')['selected'], [gene(1), gene(2)])
        p = fixture()[1]['padj']
        self.assertEqual(self.run_audit(alpha=p)['selected'], [])
        self.assertEqual(self.run_audit(alpha=p, comparison='inclusive')['selected'], [gene(1), gene(2)])

    def test_background(self):
        self.assertEqual(len(self.run_audit()['ora_universe']), 2)
        self.assertEqual(len(self.run_audit(background='rank_eligible')['ora_universe']), 3)

    def test_policy_record(self):
        a = self.run_audit(correction_family='per_direction')
        self.assertEqual(a['policy']['correction_family'], 'per_direction')

    def test_incomplete(self):
        with self.assertRaises(ValueError): self.run_audit(fixture()[:-1])

    def test_duplicate(self):
        r = fixture(); r[-1] = copy.copy(r[0])
        with self.assertRaises(ValueError): self.run_audit(r)

    def test_wrong_bh(self):
        r = fixture(); r[0]['padj'] = 3*r[0]['pvalue']
        with self.assertRaises(ValueError): self.run_audit(r)

    def test_invalid_reasons(self):
        for idx, patch in [(2, {'padj': .5}), (3, {'base_mean': 1}), (4, {'pvalue': .2}),
                           (0, {'reason': 'unknown'}), (0, {'padj': None})]:
            with self.subTest(idx=idx, patch=patch), self.assertRaises(ValueError):
                r = fixture(); r[idx].update(patch); self.run_audit(r)

    def test_direction_p(self):
        for patch in ({'log2fc': -.36}, {'pvalue': .5}, {'statistic': float('nan')}, {'pvalue': 0}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                r = fixture(); r[0].update(patch); self.run_audit(r)

    def test_invalid_policy(self):
        for patch in ({'data_class': 'real'}, {'background': 'auto'}, {'comparison': 'auto'},
                      {'correction_family': 'auto'}, {'method': 'other'}, {'contrast': ('A', 'A')}):
            with self.subTest(patch=patch), self.assertRaises(ValueError): self.run_audit(**patch)

    def test_order(self):
        self.assertEqual(self.run_audit(fixture()[::-1]), self.run_audit())

    def test_declared_universe(self):
        with self.assertRaises(ValueError): self.run_audit(ids=[gene(i) for i in (1, 2, 3, 4, 6)])


if __name__ == '__main__': unittest.main()
