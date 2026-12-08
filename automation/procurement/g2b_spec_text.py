"""Bounded, read-only text adapters. Output is unverified candidate evidence, never a visual review."""
import argparse,json,re,struct,sys,unittest,zlib
from pathlib import Path

MAX_FILE=20*1024*1024
MAX_STREAM=16*1024*1024
MAX_TEXT=4_000_000
MAX_PAGES=120
class Blocked(ValueError):pass

def inflate(raw):
    obj=zlib.decompressobj(-15)
    out=obj.decompress(raw,MAX_STREAM+1)
    if len(out)>MAX_STREAM or obj.unconsumed_tail or not obj.eof:raise Blocked("compressed stream exceeds cap or is truncated")
    return out

def paragraph_text(raw):
    # HWP 5 inline/extended controls occupy eight UTF-16 code units.
    if len(raw)%2:raise Blocked("invalid UTF-16 text record")
    units=list(struct.unpack("<"+"H"*(len(raw)//2),raw));out=[];i=0
    single={0,10,13,24,25,30,31}
    while i<len(units):
        v=units[i]
        if v<32:
            if v in (10,13):out.append(10)
            elif v==9:out.append(32)
            if v in single:i+=1
            else:
                if i+8>len(units):raise Blocked("truncated HWP control")
                out.append(32);i+=8
        else:out.append(v);i+=1
    return struct.pack("<"+"H"*len(out),*out).decode("utf-16le",errors="replace")

def hwp_records(raw):
    pos=0;parts=[];chars=0;count=0
    while pos<len(raw):
        if len(raw)-pos<4:raise Blocked("truncated HWP record header")
        head=struct.unpack_from("<I",raw,pos)[0];pos+=4
        tag=head&1023;size=head>>20
        if size==4095:
            if len(raw)-pos<4:raise Blocked("truncated extended size")
            size=struct.unpack_from("<I",raw,pos)[0];pos+=4
        if size>MAX_STREAM or pos+size>len(raw):raise Blocked("invalid HWP record size")
        count+=1
        if count>250000:raise Blocked("record limit")
        if tag==67:
            t=paragraph_text(raw[pos:pos+size])
            chars+=len(t)
            if chars>MAX_TEXT:raise Blocked("text limit")
            parts.append(t)
        pos+=size
    return "\n".join(parts)

def hwp_text(path):
    import olefile
    with olefile.OleFileIO(str(path)) as ole:
        if not ole.exists("FileHeader") or ole.get_size("FileHeader")!=256:raise Blocked("unsupported HWP format")
        head=ole.openstream("FileHeader").read(256)
        if not head.startswith(b"HWP Document File") or head[35]!=5:raise Blocked("not HWP v5")
        flags=struct.unpack_from("<I",head,36)[0]
        if flags&(2|4|16|1024):raise Blocked("protected HWP")
        sections=[p for p in ole.listdir(streams=True,storages=False) if len(p)==2 and p[0]=="BodyText" and re.fullmatch(r"Section\d+",p[1])]
        if not sections or len(sections)>120:raise Blocked("invalid section count")
        parts=[];total=0
        for p in sorted(sections,key=lambda p:int(p[1][7:])):
            size=ole.get_size(p)
            if size>MAX_STREAM:raise Blocked("HWP stream cap")
            raw=ole.openstream(p).read(MAX_STREAM+1)
            if len(raw)>MAX_STREAM:raise Blocked("HWP stream cap")
            text=hwp_records(inflate(raw) if flags&1 else raw)
            total+=len(text)
            if total>MAX_TEXT:raise Blocked("total text cap")
            parts.append(("/".join(p),text))
        return parts

def pdf_text(path):
    from pypdf import PdfReader
    r=PdfReader(str(path),strict=False)
    if r.is_encrypted:raise Blocked("encrypted PDF")
    if len(r.pages)>MAX_PAGES:raise Blocked("page count cap")
    parts=[];total=0
    for i,page in enumerate(r.pages,1):
        text=page.extract_text() or ""
        total+=len(text)
        if total>MAX_TEXT:raise Blocked("total text cap")
        parts.append(("page:"+str(i),text))
    return parts

def parse(path):
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=MAX_FILE:raise Blocked("file size or type")
    if path.suffix.lower()==".pdf":return pdf_text(path)
    if path.suffix.lower()==".hwp":return hwp_text(path)
    raise Blocked("unsupported format")
class Tests(unittest.TestCase):
    def test_records(self):
        raw="분석 시료 45명\r".encode("utf-16le")
        self.assertIn("45명",hwp_records(struct.pack("<I",(len(raw)<<20)|67)+raw))
        with self.assertRaises(Blocked):hwp_records(struct.pack("<I",(100<<20)|67)+raw)
    def test_controls(self):
        raw=struct.pack("<9H",9,0,0,0,0,0,0,9,65)
        self.assertEqual(paragraph_text(raw),"  A")
    def test_inflate(self):
        obj=zlib.compressobj(wbits=-15);blob=obj.compress(b"abc")+obj.flush()
        self.assertEqual(inflate(blob),b"abc")
        with self.assertRaises((Blocked,zlib.error)):inflate(blob[:-1])
    def test_pdf_blank(self):
        from pypdf import PdfWriter
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"blank.pdf";w=PdfWriter();w.add_blank_page(200,200)
            with p.open("wb") as f:w.write(f)
            self.assertEqual(pdf_text(p),[("page:1","")])
    def test_ole_dependency(self):
        import olefile
        self.assertTrue(callable(olefile.OleFileIO))
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--file",type=Path);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.file:p.error("document required")
    try:
        parts=parse(a.file)
        print(json.dumps({"parts":parts},ensure_ascii=True))
        return 0
    except Exception as e:
        # Do not emit raw parser diagnostics or source text in errors.
        print(json.dumps({"error":type(e).__name__},ensure_ascii=True))
        return 2
if __name__=="__main__":raise SystemExit(main())
