import unittest
import source_adapters as a
G1,G2,G3="ENSG00000000001","ENSG00000000002","ENSG00000000003"
P="R-HSA-999999999"
def rr(g=G1,p=P,label="Synthetic pathway",species="Homo sapiens"):
    return "\t".join([g,p,"https://example.invalid/test",label,"IEA",species])
def gaf(protein="TEST1",relation="involved_in",tax="taxon:9606",db="UniProtKB",ext="",form=""):
    return "\t".join([db,protein,"SYN",relation,"GO:9999999","PMID:0","EXP","","P","","","protein",tax,"20261207","TEST",ext,form])
def rb(rows): return ("\n".join(rows)+"\n").encode()
def gb(rows): return rb(["!gaf-version: 2.2"]+rows)

class AdapterTests(unittest.TestCase):
    def test_reactome_filter_accounting(self):
        raw=rb([rr(),rr(),rr(G2),rr("ENST00000000001"),rr(G3+".1"),rr(G3,species="Mus musculus")])
        obj,m=a.reactome(raw,"synthetic-v1")
        self.assertEqual(obj["gene_sets"],{P:[G1,G2]})
        self.assertEqual(m["counts"],{"rows":6,"eligible_rows":3,"duplicate_membership":1,"non_gene_or_versioned_id":2,"nonhuman":1})
        self.assertEqual(obj["authorization"],"NOT_AUTHORIZED")
        self.assertEqual(m["raw_sha256"],a.sha(raw))
        self.assertEqual(m["canonical_sha256"],a.sha(a.canonical(obj)))
    def test_reactome_order(self):
        x,m=a.reactome(rb([rr(),rr(G2)]),"v")
        y,n=a.reactome(rb([rr(G2),rr()]),"v")
        self.assertEqual(x,y)
        self.assertEqual(m["canonical_sha256"],n["canonical_sha256"])
        self.assertNotEqual(m["raw_sha256"],n["raw_sha256"])
    def test_reactome_fail_closed(self):
        for rows in (["broken"],[rr(p="R-MMU-1")],[rr(),rr(label="conflict")],[rr("ENST00000000001")]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                a.reactome(rb(rows),"v")
    def test_go_filter_accounting(self):
        rows=[gaf(),gaf(),gaf("TEST2"),gaf("AMB"),gaf("MISS"),gaf(relation="NOT|involved_in"),
              gaf(tax="taxon:10090"),gaf(db="Other"),gaf(ext="part_of(X)"),gaf(form="TEST1-2"),
              gaf(tax="taxon:9606|taxon:10090")]
        obj,m=a.go_gaf(gb(rows),"v",{"TEST1":[G1],"TEST2":[G2],"AMB":[G1,G3]})
        self.assertEqual(obj["gene_sets"],{"GO:9999999":[G1,G2]})
        self.assertEqual(m["counts"],{"rows":11,"eligible_rows":3,"duplicate_membership":1,"ambiguous":1,
                "unmapped":1,"negated":1,"nonhuman":1,"unsupported_context_or_namespace":4})
        self.assertEqual(m["mapping_authorization"],"NOT_AUTHORIZED")
    def test_go_mapping_digest(self):
        raw=gb([gaf()])
        x,m=a.go_gaf(raw,"v",{"TEST1":[G1]})
        y,n=a.go_gaf(raw,"v",{"TEST1":[G2]})
        self.assertNotEqual(m["mapping_sha256"],n["mapping_sha256"])
        self.assertNotEqual(m["canonical_sha256"],n["canonical_sha256"])
    def test_go_fail_closed(self):
        for raw,mapping in ((rb([gaf()]),{"TEST1":[G1]}),(gb(["broken"]),{}),
                            (gb([gaf()]),{"TEST1":[G1,G1]}),(gb([gaf()]),{"TEST1":["SYN"]}),
                            (gb([gaf(relation="NOT|involved_in")]),{"TEST1":[G1]})):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                a.go_gaf(raw,"v",mapping)
    def test_no_source_authorization(self):
        import engine
        obj,_=a.reactome(rb([rr()]),"synthetic-v1")
        with self.assertRaises(ValueError):
            engine.load_sets(obj,{"species":"Homo sapiens","id_namespace":"Ensembl_gene"})
if __name__=="__main__":
    unittest.main()
