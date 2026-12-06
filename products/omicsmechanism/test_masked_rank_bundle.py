import itertools
import math
import tempfile
import unittest
from pathlib import Path
import engine
import masked_rank_bundle as b

# Independent dense running sum; evaluate at tied block boundaries only.
def oracle(stats, members):
    order=sorted(stats,key=lambda g:(-stats[g],g)); hits=set(members)&set(order)
    total=sum(abs(stats[g]) for g in hits); n=len(order)-len(hits)
    walk=0.; vals=[0.]
    for i,g in enumerate(order):
        walk += abs(stats[g])/total if g in hits else -1/n
        if i+1==len(order) or stats[g]!=stats[order[i+1]]: vals.append(walk)
    return max(abs(v) for v in vals)

class Tests(unittest.TestCase):
    def test_independent_exact(self):
        for s in ('unique','ties'):
            a=b.demo(s); stats=a['ranking']
            for r in a['tie_block']['rows']:
                if r['status']!='TESTED': continue
                members=a['inputs']['gene_sets'][r['pathway']]
                v=oracle(stats,members)
                null=[oracle(stats,m) for m in itertools.combinations(stats,r['mapped_members'])]
                self.assertAlmostEqual(v,r['absolute_es'],places=12)
                self.assertAlmostEqual(sum(x>=v-1e-12 for x in null)/len(null),r['p_two_sided'],places=12)
    def test_masks(self):
        for s in ('unique','ties'):
            a=b.demo(s); m=a['ora']['masks']; self.assertEqual(set(a['ranking']),set(m['rank_eligible']))
            self.assertEqual(len(a['ranking']),10); self.assertEqual(len(m['bh_family']),8)
            self.assertEqual(len(a['ora']['results']),15)
            self.assertNotIn('ENSG00000000012',a['ranking'])
    def test_ties(self):
        a=b.demo('ties'); self.assertEqual(a['legacy_rank']['reason'],'tied_ranks')
        self.assertEqual(a['tie_block']['tied_genes'],2)
        self.assertEqual(b.demo('unique')['legacy_rank']['tested_family_size'],3)
    def test_not_tested(self):
        for s in ('unique','ties'):
            a=b.demo(s); rows=a['tie_block']['rows']; self.assertEqual(len(rows),5)
            self.assertEqual(sum(r['status']=='NOT_TESTED' for r in rows),2)
    def test_bundle(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)/'one'; other=Path(t)/'two'; b.run(root); b.run(other)
            for p in root.iterdir(): self.assertEqual(p.read_bytes(),(other/p.name).read_bytes())
            sha=engine.sha((root/'manifest.json').read_bytes()); b.verify(root,sha)
            with self.assertRaises(FileExistsError): b.run(root)
            with self.assertRaises(ValueError): b.verify(root,'0'*64)
            (root/'ties.json').write_text('tamper')
            with self.assertRaises(ValueError): b.verify(root,sha)
    def test_invalid_scenario(self):
        with self.assertRaises(ValueError): b.demo('external')

if __name__=='__main__': unittest.main()
