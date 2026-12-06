import io
import stat
import unittest
import zipfile
import gmt_quarantine as q
import engine

def archive(rows, member=q.MEMBER, extra=None, symlink=False, compression=zipfile.ZIP_DEFLATED):
    f=io.BytesIO()
    with zipfile.ZipFile(f,"w",compression=compression) as z:
        info=zipfile.ZipInfo(member)
        info.compress_type=compression
        if symlink:
            info.create_system=3
            info.external_attr=(stat.S_IFLNK | 0o777)<<16
        z.writestr(info,rows.encode() if isinstance(rows,str) else rows)
        if extra: z.writestr(extra,b"synthetic")
    return f.getvalue()

A="Synthetic pathway A\tR-HSA-999999991\tSYN_A\tSYN_B\tSYN_A\n"
B="Synthetic pathway B\tR-HSA-999999992\tSYN_C\n"
class GMTTests(unittest.TestCase):
    def test_lineage(self):
        raw=archive(A+B);obj,m=q.convert(raw,"fixture",len(raw))
        self.assertEqual(m["raw_sha256"],q.sha(raw))
        self.assertEqual(m["decoded_sha256"],q.sha((A+B).encode()))
        self.assertEqual(m["canonical_sha256"],q.sha(q.canonical(obj)))
        self.assertEqual(m["counts"]["input_memberships"],4)
        self.assertEqual(m["counts"]["duplicate_memberships"],1)
        self.assertEqual(m["counts"]["unique_memberships"],3)
        self.assertEqual(m["analysis_authorization"],"DENY")
    def test_canonical_order(self):
        x,m=q.convert(archive(A+B),"fixture")
        y,n=q.convert(archive(B+A),"fixture")
        self.assertEqual(x,y)
        self.assertEqual(m["canonical_sha256"],n["canonical_sha256"])
        self.assertNotEqual(m["decoded_sha256"],n["decoded_sha256"])
    def test_bad_archive(self):
        for raw in (b"invalid",archive(A,member="../ReactomePathways.gmt"),
                    archive(A,extra="extra.txt"),archive(A,symlink=True),
                    archive(A,compression=zipfile.ZIP_BZIP2)):
            with self.subTest(raw=raw[:20]),self.assertRaises(ValueError): q.convert(raw,"fixture")
    def test_size_bounds(self):
        raw=archive(A)
        with self.assertRaises(ValueError): q.convert(raw,"fixture",len(raw)+1)
        with self.assertRaises(ValueError): q.convert(b"x"*(q.MAX_ARCHIVE+1),"fixture")
        # Highly compressible member exceeds declared decoded cap.
        with self.assertRaises(ValueError): q.convert(archive(b"A"*(q.MAX_DECODED+1)),"fixture")
    def test_bad_rows(self):
        for row in (A+A,"broken\n",A.replace("R-HSA","R-MMU"),
                    A.replace("SYN_A","bad token"),A.replace("SYN_A",""),""):
            with self.subTest(row=row),self.assertRaises(ValueError): q.convert(archive(row),"fixture")
    def test_invalid_utf8(self):
        with self.assertRaises(ValueError): q.convert(archive(b"\xff"),"fixture")
    def test_crc(self):
        raw=bytearray(archive(A,compression=zipfile.ZIP_STORED))
        i=raw.index(b"Synthetic")
        raw[i]=ord("X")
        with self.assertRaises(ValueError): q.convert(bytes(raw),"fixture")
    def test_not_authorized(self):
        obj,_=q.convert(archive(A),"fixture")
        with self.assertRaises(ValueError): engine.load_sets(obj,{"species":"Homo sapiens","id_namespace":"HGNC_symbol"})
if __name__=="__main__": unittest.main()
