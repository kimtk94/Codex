import copy
import math
import unittest
import numpy as np
from scipy.stats import pearsonr
from two_visit_adapter import analyze


def fixture(n=8):
    h,m=[],[]
    for i in range(n):
        for j,v in enumerate(('pre','post')):
            h.append(dict(sample=f'h{i}_{j}',subject=f's{i}',visit=v,value=i+j*(i%3)))
            m.append(dict(sample=f'm{i}_{j}',subject=f's{i}',visit=v,value=[10+i+j*(i%4),20+j]))
    return h,m


def run(h,m,**kw):
    return analyze(h,m,**(dict(visits=('pre','post'),target='A',reference='B',data_class='synthetic')|kw))


class Tests(unittest.TestCase):
    def test_alignment_and_oracle(self):
        h,m=fixture(); a=run(h,m); self.assertEqual(a,run(h[::-1],m[::2]+m[1::2]))
        self.assertEqual(a['n_subjects'],8)
        for name,x,y in [('within_change','host_change','microbe_logratio_change'),('between_mean','host_mean','microbe_logratio_mean')]:
            self.assertAlmostEqual(a['results'][name]['r'],pearsonr([p[x] for p in a['pairs']],[p[y] for p in a['pairs']]).statistic,places=13)
        self.assertAlmostEqual(a['pairs'][1]['microbe_logratio_change'],math.log((12/21)/(11/20)),places=13)
    def test_reversed_visits(self):
        h,m=fixture(); a=run(h,m); b=run(h,m,visits=('post','pre'))
        self.assertEqual(a['results'],b['results'])
        for x,y in zip(a['pairs'],b['pairs']): self.assertEqual(x['host_change'],-y['host_change'])
    def test_missing_and_extra(self):
        h,m=fixture()
        for x,y in [(h[:-1],m),(h[:-1],m[:-1]),(h+[dict(h[0],sample='extra',visit='extra')],m+[dict(m[0],sample='extra',visit='extra')])]:
            with self.assertRaises(ValueError): run(x,y)
    def test_duplicates(self):
        h,m=fixture()
        for extra in [dict(h[0],sample='new'),dict(h[0],subject='new')]:
            with self.assertRaises(ValueError): run(h+[extra],m)
    def test_invalid(self):
        h,m=fixture()
        for val in [[0,1],[1,-1],[True,2],[1.1,2]]:
            q=copy.deepcopy(m);q[0]['value']=val
            with self.assertRaises(ValueError): run(h,q)
        for kw in [dict(data_class='real'),dict(reference='A'),dict(visits=('pre','pre'))]:
            with self.assertRaises(ValueError): run(h,m,**kw)
    def test_constant_and_gate(self):
        h,m=fixture()
        for r in h: r['value']=1
        a=run(h,m);self.assertIsNone(a['results']['within_change']['r']);self.assertFalse(a['association_inference_authorized']);self.assertEqual(a['host_inference'],'DENY')
    def test_random_oracle(self):
        rng=np.random.default_rng(1207)
        for n in (4,8,24,100):
            for _ in range(20):
                h,m=fixture(n); x=rng.normal(size=(n,2)); c=rng.integers(1,1000,size=(n,2,2)); z=np.log(c[:,:,0]/c[:,:,1])
                for i in range(n*2): h[i]['value']=float(x.flat[i]);m[i]['value']=c.reshape(-1,2)[i].tolist()
                a=run(h,m)
                self.assertAlmostEqual(a['results']['within_change']['r'],pearsonr(np.diff(x).ravel(),np.diff(z).ravel()).statistic,places=12)
                self.assertAlmostEqual(a['results']['between_mean']['r'],pearsonr(x.mean(1),z.mean(1)).statistic,places=12)

if __name__=='__main__': unittest.main()
