"""Evidence candidates from source-linked text. No automatic approval or unit-price estimates."""
import argparse,csv,hashlib,json,os,re,subprocess,sys,unicodedata,unittest,zipfile
from pathlib import Path,PurePosixPath
from collections import Counter
from xml.etree import ElementTree as ET

MAX_TEXT=4_000_000
MAX_MEMBERS=500
PATTERNS={
 "quantity":re.compile(r"(?<![\d.,])(?P<value>\d{1,3}(?:,\d{3})+|\d{1,7})\s*(?P<unit>마리|검체|시료|샘플|명|건|samples?|specimens?|participants?)\b",re.I),
 "sequencing_depth":re.compile(r"(?<![\d.])(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>Gb|GB|Gbp|M reads|million reads|[xX] coverage)\b"),
 "read_length":re.compile(r"(?<!\d)(?P<value>\d{2,4})\s*(?P<unit>bp)\b",re.I),
 "platform":re.compile(r"\b(?:NovaSeq(?:\s*X(?:\s*Plus)?)?|NextSeq|MiSeq|PacBio|Revio|PromethION|Nanopore|Visium|Xenium|CosMx|Olink|Exploris\s*480|DIA|PEA|LC[- ]MS|Sanger|Axiom)\b",re.I),
 "restriction":re.compile(r"(?:하도급|재위탁|공동수급|공동계약|직접수행|직접 수행|국내 소재|국내소재|장비 보유|장비보유|보안|subcontract|consortium)",re.I),
}
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def hwpx_text(path):
    # Read only section XML in memory; no extraction, macros, remote relationships or DTDs.
    result=[]
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        if len(infos)>MAX_MEMBERS:raise ValueError("archive member cap")
        sections=[i for i in infos if re.fullmatch(r"Contents/section\d+\.xml",i.filename)]
        if not sections or sum(i.file_size for i in sections)>MAX_TEXT:raise ValueError("section size cap")
        names=[i.filename for i in sections]
        if len(names)!=len(set(names)):raise ValueError("duplicate sections")
        for i in sorted(sections,key=lambda v:int(re.search(r"(\d+)\.xml",v.filename)[1])):
            if i.flag_bits&1 or i.file_size>MAX_TEXT or i.file_size/max(1,i.compress_size)>200:raise ValueError("unsafe XML member")
            b=z.read(i)
            if b"<!DOCTYPE" in b.upper() or b"<!ENTITY" in b.upper():raise ValueError("DTD forbidden")
            root=ET.fromstring(b)
            paras=[]
            for node in root.iter():
                if node.tag.split("}")[-1]=="p":
                    s="".join(x.text or "" for x in node.iter() if x.tag.split("}")[-1]=="t")
                    if s.strip():paras.append(s)
            result.append((i.filename,"\n".join(paras)))
    return result

def extract_candidates(text,locator):
    text=unicodedata.normalize("NFKC",text)
    if len(text)>MAX_TEXT:raise ValueError("text cap")
    out=[]
    for i,line in enumerate(text.splitlines(),1):
        line=" ".join(line.split())
        if not line:continue
        for field,pat in PATTERNS.items():
            for m in pat.finditer(line):
                # A number + unit without contextual language is not a specimen count.
                context=line[max(0,m.start()-90):min(len(line),m.end()+90)]
                if field=="quantity" and not re.search(r"시료|검체|샘플|대상자|참여자|분석|추출|sample|specimen|participant",context,re.I):continue
                gd=m.groupdict()
                out.append({"field":field,"matched_text":m.group(),"value":gd.get("value",""),"unit":gd.get("unit",""),
                    "locator":locator,"line":i,"snippet":context,"status":"unverified_candidate"})
    return out

def adapter_text(path,python):
    # Only the child parser needs optional dependencies. Do not pass API keys or
    # Drive credentials in its environment. This is a timeout boundary, not a sandbox.
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","PATH","TEMP","TMP","LANG","LC_ALL")}
    env["PYTHONUTF8"]="1"
    try:
        p=subprocess.run([str(python),str(Path(__file__).with_name("g2b_spec_text.py")),"--file",str(path.resolve())],capture_output=True,timeout=35,env=env)
        if len(p.stdout)>MAX_TEXT*7:raise ValueError("adapter output cap")
        obj=json.loads(p.stdout)
        if p.returncode!=0:
            error=obj.get("error","unknown")
            return [],"adapter_"+(error if isinstance(error,str) and re.fullmatch(r"[A-Za-z_]{1,80}",error) else "unknown")
        parts=obj["parts"]
        if not isinstance(parts,list) or any(not isinstance(x,list) or len(x)!=2 or not all(isinstance(v,str) for v in x) for x in parts):raise ValueError("adapter output schema")
        if sum(len(x[1]) for x in parts)>MAX_TEXT:raise ValueError("adapter text cap")
        return parts,""
    except subprocess.TimeoutExpired:return [],"adapter_timeout"
    except (OSError,ValueError,KeyError):return [],"adapter_failed"

def process(work,limit,python=sys.executable):
    folder=work/"attachments"; ledger={}
    for line in (folder/"download_ledger.jsonl").read_text(encoding="utf-8").splitlines():
        r=json.loads(line)
        if r.get("status")=="downloaded":ledger[r["local_file"]]=r
    out=work/"analysis"/"spec_candidates";out.mkdir(parents=True,exist_ok=True)
    candidates=[];status=[]
    for fname,r in sorted(ledger.items())[:limit]:
        p=folder/fname
        if Path(fname).name!=fname or p.is_symlink() or not p.is_file() or sha(p)!=r["sha256"]:raise ValueError("unverified source")
        meta={"bid_no":r["bid_no"],"bid_order":r["bid_order"],"local_file":fname,"sha256":r["sha256"]}
        if p.suffix.lower() not in (".pdf",".hwp",".hwpx"):
            status.append({**meta,"state":"unsupported_format","candidate_count":0});continue
        try:
            if p.suffix.lower()==".hwpx":
                parts=hwpx_text(p);error=""
            else:
                parts,error=adapter_text(p,python)
            if error:
                status.append({**meta,"state":error,"candidate_count":0});continue
            if not any(t.strip() for _,t in parts):
                status.append({**meta,"state":"no_text_layer_or_empty","candidate_count":0});continue
            found=[{**meta,**x} for loc,t in parts for x in extract_candidates(t,loc)]
            candidates.extend(found);status.append({**meta,"state":"candidate_review_required","candidate_count":len(found)})
        except (ValueError,ET.ParseError,zipfile.BadZipFile,RuntimeError) as e:
            status.append({**meta,"state":"blocked_"+type(e).__name__,"candidate_count":0})
    (out/"candidates.json").write_text(json.dumps(candidates,ensure_ascii=False,indent=2),encoding="utf-8")
    (out/"document_status.json").write_text(json.dumps(status,ensure_ascii=False,indent=2),encoding="utf-8")
    report={"documents":len(status),"states":dict(Counter(x["state"] for x in status)),"candidate_fields":dict(Counter(x["field"] for x in candidates)),"review_required":True}
    (out/"summary.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report

class Tests(unittest.TestCase):
    def test_quantity(self):
        a=extract_candidates("분석 대상 시료: 총 1,152마리\n계약금액 300만원\n참여자 45명","page:2")
        self.assertEqual([x["value"] for x in a if x["field"]=="quantity"],["1,152","45"])
        self.assertTrue(all(x["status"]=="unverified_candidate" for x in a))
    def test_platform(self):
        a=extract_candidates("Olink PEA 및 LC-MS, 150 bp, 하도급 금지","page:3")
        self.assertEqual(sum(x["field"]=="platform" for x in a),3)
        self.assertTrue(any(x["field"]=="restriction" for x in a))
    def test_no_count_assumption(self):
        self.assertEqual(extract_candidates("계약 서류 3건","page:1"),[])
    def test_safe_hwpx(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"a.hwpx"
            with zipfile.ZipFile(p,"w") as z:z.writestr("Contents/section0.xml","<s><p><t>분석 시료 20명</t></p></s>")
            self.assertEqual(hwpx_text(p)[0][1],"분석 시료 20명")
            with zipfile.ZipFile(p,"w") as z:z.writestr("Contents/section0.xml","<!DOCTYPE x [<!ENTITY e 'bad'>]><x>&e;</x>")
            with self.assertRaises(ValueError):hwpx_text(p)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--limit",type=int,default=200);p.add_argument("--adapter-python",type=Path,default=Path(sys.executable));p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work or not 1<=a.limit<=1000:p.error("work and bounded limit required")
    print(json.dumps(process(a.work,a.limit,a.adapter_python),ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
