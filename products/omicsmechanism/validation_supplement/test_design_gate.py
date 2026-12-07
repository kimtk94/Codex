import unittest
from design_gate import gate

def paired(n):return [dict(id=f'{i}-{g}',unit=str(i),group=g,guide='aggregated') for i in range(n) for g in ('C','T')]
def independent(n):return [dict(id=str(i),unit=str(i),group='C' if i<n else 'T',guide='aggregate') for i in range(2*n)]
def call(s=None,d='paired',m=40,c='BH',b='synthetic_randomized'):return gate(paired(8) if s is None else s,d,[str(i) for i in range(m)],c,b)
class Gate(unittest.TestCase):
 def test_pairs(self):self.assertEqual(call()['allocations'],256)
 def test_floor(self):self.assertEqual(call()['p_lower_bound'],2/256)
 def test_no_authorization(self):self.assertFalse(call()['scientific_significance_authorized'])
 def test_by8(self):self.assertTrue(call(c='BY')['any_rejection_possible']);self.assertFalse(call(c='BY')['isolated_minimum_rejection_possible'])
 def test_by7(self):self.assertFalse(call(paired(7),c='BY')['any_rejection_possible'])
 def test_bh8(self):self.assertTrue(call()['any_rejection_possible']);self.assertFalse(call()['isolated_minimum_rejection_possible'])
 def test_holm8(self):self.assertFalse(call(c='Holm')['any_rejection_possible'])
 def test_independent(self):self.assertEqual(call(independent(6),'independent')['allocations'],924)
 def test_duplicate(self):
  with self.assertRaises(ValueError):call(paired(8)+[paired(8)[0]])
 def test_guide(self):
  with self.assertRaises(ValueError):call(paired(8)+[dict(id='extra',unit='0',group='C',guide='g2')])
 def test_missing(self):
  with self.assertRaises(ValueError):call(paired(8)[:-1])
 def test_repeated_unit(self):
  s=independent(4);s[-1]['unit']=s[0]['unit']
  with self.assertRaises(ValueError):call(s,'independent')
 def test_confounded(self):
  s=independent(4)
  for x in s:x['block']=x['group']
  with self.assertRaises(ValueError):call(s,'blocked')
 def test_unverified(self):self.assertIn('UNVERIFIED_EXCHANGEABILITY',call(b='unverified')['reasons'])
 def test_bad_symmetry(self):
  with self.assertRaises(ValueError):call(independent(4),'independent',b='synthetic_symmetric_pairs')
 def test_duplicates_family(self):
  with self.assertRaises(ValueError):gate(paired(8),'paired',['x','x'],'BH','unverified')
 def test_no_real_basis(self):
  with self.assertRaises(ValueError):call(b='verified_real')
if __name__=='__main__':unittest.main()
