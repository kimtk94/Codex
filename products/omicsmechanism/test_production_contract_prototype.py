import json
import math
import unittest
from production_contract_prototype import preflight, digest, FIELDS

A, B = 'ENSG00000000001', 'ENSG00000000002'
META = dict(data_class='synthetic', species='Homo sapiens', id_namespace='Ensembl_gene_unversioned', namespace_release='synthetic-v1', statistic_type='wald_z', pvalue_method='two_sided_normal', effect_type='unshrunk', adjustment='BH_all_tested', contrast_definition='numerator_minus_denominator', numerator='treated', denominator='control')


def fixture(ids=(A, B), z=(2., 1.)):
    p = [math.erfc(abs(x)/math.sqrt(2)) for x in z]
    q = [min(1., 2*p[0], p[1]), p[1]]
    raw = ('\t'.join(FIELDS)+'\n'+''.join(f'{g}\t{x}\t{x}\t{v}\t{w}\n' for g,x,v,w in zip(ids,z,p,q))).encode()
    u = json.dumps(dict(data_class='synthetic',namespace_release='synthetic-v1',tested_gene_ids=list(ids))).encode()
    return raw, u


class ContractTests(unittest.TestCase):
    def check(self, raw=None, u=None, patch=None, sha=None):
        r, v = fixture()
        u = v if u is None else u
        return preflight(r if raw is None else raw, u, digest(u) if sha is None else sha, {**META, **(patch or {})})

    def test_valid(self):
        out = self.check()
        self.assertEqual(out['n_genes'], 2)
        self.assertEqual(out['authorization'], 'NOT_AUTHORIZED')
        self.assertEqual(out['upstream_completeness'], 'NOT_AUTHENTICATED')

    def test_ties(self):
        r,u = fixture(z=(2.,2.))
        self.assertEqual(self.check(r,u)['n_genes'],2)

    def test_id_rejections(self):
        for bad in ('BAD ID','NOT_AN_ENSEMBL_ID',A+'.7',A+'\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(*fixture(ids=(A,bad)))

    def test_duplicate_universe(self):
        with self.assertRaises(ValueError): self.check(*fixture(ids=(A,A)))

    def test_missing_row(self):
        r,u = fixture()
        with self.assertRaises(ValueError): self.check(b'\n'.join(r.splitlines()[:-1])+b'\n',u)

    def test_duplicate_row(self):
        r,u = fixture()
        with self.assertRaises(ValueError): self.check(r+r.splitlines()[1]+b'\n',u)

    def test_hash_mismatch(self):
        with self.assertRaises(ValueError): self.check(sha='0'*64)

    def test_meta_rejections(self):
        for k,v in [('data_class','real'),('species','mouse'),('namespace_release','other'),('pvalue_method','one_sided'),('effect_type','shrunk'),('adjustment','unknown'),('statistic_type','t'),('numerator','control')]:
            with self.subTest(k=k), self.assertRaises(ValueError): self.check(patch={k:v})

    def test_p_q_rejections(self):
        r,u = fixture()
        for index,val in [(1,'-2'),(2,'nan'),(2,'0.01'),(3,'0'),(3,'0.8'),(4,'0.001'),(4,'nan')]:
            lines=r.decode().splitlines(); cols=lines[1].split('\t'); cols[index]=val; lines[1]='\t'.join(cols)
            with self.subTest(index=index,val=val), self.assertRaises(ValueError): self.check(('\n'.join(lines)+'\n').encode(),u)

    def test_extreme_tail(self):
        r,u=fixture(z=(40.,1.))
        with self.assertRaises(ValueError): self.check(r,u)

    def test_duplicate_manifest_key(self):
        r,u=fixture(); u=u[:-1]+b', "data_class":"synthetic"}'
        with self.assertRaises(ValueError): self.check(r,u)

    def test_byte_limit(self):
        with self.assertRaises(ValueError): self.check(b'x'*8_000_001)

    def test_row_order(self):
        r,u=fixture(); h,a,b=r.splitlines()
        self.assertEqual(self.check(b'\n'.join((h,b,a))+b'\n',u)['n_genes'],2)

if __name__ == '__main__': unittest.main()
