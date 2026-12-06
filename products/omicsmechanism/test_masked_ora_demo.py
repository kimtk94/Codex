import itertools
import unittest
from masked_ora_demo import demo
from scipy.stats import hypergeom
from statsmodels.stats.multitest import multipletests

class IntegrationTests(unittest.TestCase):
    def test_oracles(self):
        for comparison, background, correction in itertools.product(
                ('strict','inclusive'), ('bh_family','rank_eligible'), ('joint_directions','per_direction')):
            with self.subTest(comparison=comparison, background=background, correction=correction):
                a=demo(comparison,background,correction)
                rows=a['results']
                self.assertEqual(len(rows),15)
                for r in rows:
                    p=hypergeom.sf(r['overlap']-1,r['universe_size'],r['pathway_size'],r['selected_size'])
                    self.assertAlmostEqual(r['pvalue'],p,places=13)
                groups=[rows] if correction=='joint_directions' else [rows[i:i+5] for i in (0,5,10)]
                for group in groups:
                    q=multipletests([r['pvalue'] for r in group],method='fdr_bh')[1]
                    for r,v in zip(group,q): self.assertAlmostEqual(r['padj'],v,places=13)
    def test_masks_and_counts(self):
        a=demo(); b=demo('inclusive','rank_eligible')
        self.assertEqual(len(a['masks']['rows']),12)
        self.assertEqual(len(a['masks']['bh_family']),8)
        self.assertEqual(len(a['masks']['rank_eligible']),10)
        self.assertEqual(len(a['masks']['selected']),3)
        self.assertEqual(len(b['masks']['selected']),4)
        self.assertEqual(a['results'][0]['universe_size'],8)
        self.assertEqual(b['results'][0]['universe_size'],10)
        self.assertIsNone(a['masks']['rows'][8]['padj'])
    def test_direction(self):
        a=demo()['results']; q={r['direction']:r['selected_size'] for r in a}
        self.assertEqual(q,{'all':3,'up':1,'down':2})
    def test_zero_overlap(self):
        rows=demo()['results']; zero=[r for r in rows if r['pathway'] in ('outside','unmapped')]
        self.assertEqual(len(zero),6)
        self.assertTrue(all(r['overlap']==0 and r['pvalue']==1 and r['padj']==1 for r in zero))
    def test_gate(self):
        a=demo(); self.assertEqual(a['authorization'],'NOT_AUTHORIZED')
        self.assertEqual(a['scientific_validation'],'HOLD')
        for kwargs in ({'comparison':'auto'},{'background':'auto'},{'correction_family':'auto'}):
            with self.assertRaises(ValueError): demo(**kwargs)
    def test_repeat(self): self.assertEqual(demo(),demo())

if __name__=='__main__': unittest.main()
