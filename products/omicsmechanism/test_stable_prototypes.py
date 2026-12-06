import math, unittest, random
from fractions import Fraction
from itertools import combinations
from test_input_preflight import fixture
from integration_preflight import exact_signed
from stable_prototypes import exact_family, relative_zero_clr

class TestStable(unittest.TestCase):
    def test_offset(self):
        for offset in [0,10**10,10**12,10**14,10**15]:
            m,x=fixture();x[0]=[offset+a for a in [4,1,3,2]]
            r=exact_family(m,x,{'R':{'G1':1}})['rows'][0]
            self.assertEqual((r['effect'],r['extreme']),(2,2))
    def test_fraction_oracle(self):
        rng=random.Random(123)
        for _ in range(100):
            m,x=fixture();x=[[rng.randint(-100,100)/7 for i in range(4)] for j in range(2)]
            z=[(Fraction(a)-Fraction(b))/2 for a,b in zip(*x)]
            def f(a):return sum(z[i] for i in a)/2-sum(z[i] for i in range(4) if i not in a)/2
            e=f((0,2));k=sum(abs(f(a))>=abs(e) for a in combinations(range(4),2))
            r=exact_family(m,x,{'R':{'G1':1,'G2':-1}})['rows'][0]
            self.assertEqual((r['effect'],r['extreme']),(float(e),k))
    def test_designs(self):
        for d, expected in [('independent', 2), ('paired', 2), ('blocked', 2)]:
            m,x=fixture(d);x[0]=[4,1,3,2]
            a=exact_family(m,x,{'R':{'G1':1}})['rows'][0]
            self.assertEqual((a['effect'],a['extreme']),(2,expected))
    def test_public_offset_regression(self):
        for offset in (0, 10**10, 10**12, 10**14, 10**15):
            m,x=fixture();x[0]=[offset+a for a in [4,1,3,2]]
            r=exact_signed(m,x,{'G1':1})
            self.assertEqual((r['effect'],r['extreme'],r['p_exact']),(2,2,2/6))
    def test_unequal_blocks_oracle(self):
        # Two blocks of sizes three and four; observed treated counts one and two.
        m,x=fixture('blocked')
        m['samples']=[dict(id=str(i),subject=str(i),block='a' if i<3 else 'b',group='A' if i in (0,3,4) else 'B') for i in range(7)]
        rng=random.Random(862)
        from itertools import product
        blocks=[tuple(range(3)),tuple(range(3,7))]
        assignments=list(product(combinations(blocks[0],1),combinations(blocks[1],2)))
        for _ in range(100):
            x=[[rng.randrange(-100,100)/7 for i in range(7)] for j in range(2)]
            z=[(Fraction(a)-Fraction(b))/2 for a,b in zip(*x)]
            def stat(a):
                return sum(sum(z[i] for i in t)/len(t)-sum(z[i] for i in b if i not in t)/(len(b)-len(t)) for b,t in zip(blocks,a))/2
            e=stat(((0,),(3,4)));extreme=sum(abs(stat(a))>=abs(e) for a in assignments)
            r=exact_signed(m,x,{'G1':1,'G2':-1})
            self.assertEqual((r['effect'],r['extreme'],r['allocations']),(float(e),extreme,18))
    def test_family(self):
        m,x=fixture();x[0]=[4,1,3,2];x[1]=[0]*4
        a,b=exact_family(m,x,{'A':{'G1':1},'B':{'G2':1}})['rows']
        self.assertAlmostEqual(a['bh'],2/3);self.assertEqual(a['by'],1);self.assertEqual(b['bh'],1)
    def test_invalid(self):
        m,x=fixture()
        for r in ({},{'A':{'absent':1}},{'A':{'G1':True}}):
            with self.assertRaises(ValueError):exact_family(m,x,r)
    def test_zero_replacement_scale(self):
        for d in (.001,.01,.05):
            r=relative_zero_clr(['a','b','c','d'],[[1,2,0,0],[10,20,0,0],[1,2,3,0]],d)
            self.assertEqual(r['removed_all_zero'],['d']);self.assertEqual(r['clr'][0],r['clr'][1]);self.assertAlmostEqual(sum(r['clr'][0]),0)
            self.assertAlmostEqual(r['clr'][0][1]-r['clr'][0][0],math.log(2))
    def test_delta_guard(self):
        with self.assertRaises(ValueError):relative_zero_clr(['a','b','c'],[[1,0,0],[0,1,1]],.5)
    def test_zero_sensitivity(self):
        a=relative_zero_clr(['a','b'],[[1,0],[0,1]],.01);b=relative_zero_clr(['a','b'],[[1,0],[0,1]],.05)
        self.assertNotEqual(math.dist(*a['clr']),math.dist(*b['clr']))
