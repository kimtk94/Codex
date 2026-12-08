"""V6 public research: paired effect precision, salt-model matrices and protein mapping.
No private data, raw reads, per-cell exports, or noncommercial metabolite tables.
"""
import argparse,csv,io,json,math,re,sys,zipfile,time
from collections import Counter,defaultdict
from pathlib import Path
from urllib.parse import urlencode,urlparse
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from xml.etree import ElementTree as ET
import numpy as np
from scipy.stats import nct,t as student_t
from scipy.special import roots_genlaguerre,ndtr
from functools import lru_cache
from scipy.optimize import brentq
from engine import fetch,require,Blocked,parse_soft,geo_url
from advance import task_hash,gsepath,sample_url
from matrix_qc import sample_files,sample_html_files,qc_10x,MAX_ARCHIVE,gzread
from followup import digest,bounded,TMT_URL
from interpretation import write_rows
import extension as v5
ROOT=Path(__file__).resolve().parent
MB=1024*1024
CROSS_SHA='94ea61c71504d6a936b8e250619e6c39b366f9f1f1bfdd9895e6d419049e871e'
SALT='GSE293074'
GENES=['Il6r','Jak1','Stat3','Cd3e','Cd4','Cd79a','Ms4a1','Cxcr5','Bcl6','Il21','Icos','Cxcl13','Socs3','Prdm1']
SALT_TASKS={f'GSM{8875821+i}':('intestine' if i<8 else 'pbmc','HS' if i<4 or 8<=i<11 else 'NS',f'Small intestine laminaproria - {"HS" if i<4 else "NS"}{i%4+1}' if i<8 else f'PBMC - {"HS" if i<11 else "NS"}{(i-8)%3+1}') for i in range(14)}
KINDS={'precision','salt','salt_group','px_xml','protein_map','tmt_mapped','geo','paper_retry','h460_retry','crc_schema'}

def registry():
    obj=json.loads((ROOT/'next_registry.json').read_text());ts=obj['tasks'];require(obj['schema_version']==1 and 0<len(ts)<=64,'registry limit');ids=set()
    for t in ts:
        require(re.fullmatch(r'[a-z0-9-]{1,64}',t['id']) and t['id'] not in ids and t['kind'] in KINDS,'bad task id/kind');ids.add(t['id']);k=t['kind']
        if k in {'precision','protein_map','tmt_mapped'}:require(1<=len(t['genes'])<=40 and len(set(t['genes']))==len(t['genes']) and all(re.fullmatch(r'[A-Z0-9-]+',g) for g in t['genes']),'invalid genes')
        if k=='salt':require(t['accession'] in SALT_TASKS and t['id']==t['accession'].lower()+'-salt-qc','invalid salt library')
        if k=='salt_group':require(t['tissue'] in {'intestine','pbmc'},'unreviewed tissue')
        if k=='px_xml':require(re.fullmatch(r'PXD\d{6}',t['accession']),'invalid project')
        if k=='geo':require(t['accession'] in {'GSE271488','GSE4536','GSE67089','GSE293074'},'unreviewed GEO')
        if k=='paper_retry':require(t['target'] in {x['id'] for x in v5.registry() if x['kind']=='paper'},'unknown paper target')
    require({t['accession'] for t in ts if t['kind']=='salt'}==set(SALT_TASKS),'incomplete salt registry');return ts

@lru_cache(maxsize=8)
def quadrature(df):
    x,w=roots_genlaguerre(128,df/2-1);return np.sqrt(2*x/df),w/w.sum()

def effect_ci(d,n,alpha=.05):
    require(math.isfinite(d) and n>=3 and 0<alpha<1,'invalid paired effect')
    stat=abs(d)*math.sqrt(n)
    width=8+stat/math.sqrt(n-1)*4
    x,w=quadrature(n-1)
    def inverse(target):return brentq(lambda nc:float(w@ndtr(stat*x-nc))-target,stat-width,stat+width,xtol=1e-9)/math.sqrt(n)
    lo,hi=inverse(1-alpha/2),inverse(alpha/2)
    return (-hi,-lo) if d<0 else (lo,hi)

def load_cross(root):
    folder=root/'v5'/'collected'/'v5-result-brm-paired-conjunction';r=json.loads((folder/'result.json').read_text());spec=next(t for t in v5.registry() if t['id']=='brm-paired-conjunction');require(r['status']=='completed' and r['task_sha256']==task_hash(spec) and r['metrics']['common_genes']==10588,'V5 provenance gate');raw=(folder/'cross_cohort.csv').read_bytes();require(digest(raw)==CROSS_SHA,'V5 statistics hash mismatch');rows=list(csv.DictReader(io.StringIO(raw.decode())));require(len(rows)==10588 and len({x['symbol'] for x in rows})==10588,'invalid gene universe');return {x['symbol']:x for x in rows}

def precision(t,root,out):
    by=load_cross(root);rows=[]
    for g in t['genes']:
        if g not in by:continue
        r=by[g];d1,d2=float(r['primary_effect']),float(r['external_effect']);p1,p2=float(r['primary_p']),float(r['external_p'])
        require(all(math.isfinite(v) for v in (d1,d2,p1,p2)) and all(0<=v<=1 for v in (p1,p2)),'invalid aggregate statistics')
        for d,n,p in [(d1,45,p1),(d2,16,p2)]:require(math.isclose(2*student_t.sf(abs(d)*math.sqrt(n),n-1),p,rel_tol=2e-5,abs_tol=1e-10),'effect/p mismatch')
        l1,h1=effect_ci(d1,45);l2,h2=effect_ci(d2,16)
        same=(h1<0 and h2<0) or (l1>0 and l2>0)
        rows.append({'gene':g,'dz45':d1,'ci95_low45':l1,'ci95_high45':h1,'dz16':d2,'ci95_low16':l2,'ci95_high16':h2,'both_pointwise_CI_same_sign':same,'conjunction_by':float(r['conjunction_by']),'both_abs_dz_ge_0_5':abs(d1)>=.5 and abs(d2)>=.5})
    require(rows,'no exact shared gene identifiers');write_rows(out/'effect_precision.csv',rows)
    return {'genes_requested':len(t['genes']),'genes_measured':len(rows),'missing_genes':[g for g in t['genes'] if g not in by],'pointwise_ci_same_sign':sum(x['both_pointwise_CI_same_sign'] for x in rows),'both_abs_dz_ge_0_5':sum(x['both_abs_dz_ge_0_5'] for x in rows),'rows':rows,'source_sha256':CROSS_SHA,'note':'Exploratory pointwise noncentral-t CIs for paired standardized differences. Selected candidates, not multiplicity-adjusted CIs, pooled effects, clinical estimates or new independent validation.'}

def salt(t):
    a=t['accession'];tissue,diet,title=SALT_TASKS[a];raw=fetch(sample_url(a),2*MB);lines=raw.decode('utf-8','replace').splitlines();require('!Sample_title = '+title in lines,'sample diet/tissue title mismatch');files=sample_files(raw,a,SALT,require,allow_empty=True)
    if not files:files=sample_files(fetch(sample_url(a,True),8*MB),a,SALT,require,allow_empty=True)
    if not files:files=sample_html_files(fetch(sample_url(a,True,True),4*MB),a,require)
    parts={};hashes={}
    for key,ending in [('barcodes.tsv.gz',('barcodes.tsv.gz',)),('features.tsv.gz',('features.tsv.gz','genes.tsv.gz')),('matrix.mtx.gz',('matrix.mtx.gz',))]:
        names=[n for n in files if n.endswith(ending)];require(len(names)==1,'unique sample matrix component missing: '+key);b=fetch(files[names[0]],MAX_ARCHIVE);parts[key]=b;hashes[names[0]]=digest(b)
    m=qc_10x(parts,GENES,require);require(m['barcodes']>0 and m['total_counts']>0,'empty library');m.update(accession=a,series=SALT,tissue=tissue,diet=diet,file_hashes=hashes,source='https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc='+a,note='Rat gene symbols exact; bulk library counts, not cell-type specific expression or patient/animal-level significance. Missing symbols not zero.');return m

def salt_group(t,root,out):
    specs=[x for x in registry() if x['kind']=='salt' and SALT_TASKS[x['accession']][0]==t['tissue']];allrows=[];missing=[]
    for s in specs:
        p=root/'salt'/('v6-result-'+s['id'])/'result.json'
        if not p.exists():missing.append(s['id']);continue
        r=json.loads(p.read_text());m=r.get('metrics',{});a=s['accession'];tissue,diet,_=SALT_TASKS[a]
        if r.get('task_sha256')!=task_hash(s) or r.get('status') not in {'completed','partial'} or m.get('accession')!=a or m.get('diet')!=diet or m.get('tissue')!=tissue:missing.append(s['id']);continue
        for g,v in m['candidates'].items():
            if v['status'] in {'observed','not_detected'}:
                require(0<=v['detected_barcodes']<=m['barcodes'] and 0<=v['total_counts']<=m['total_counts'],'invalid count metrics');allrows.append((g,diet,v['detection_fraction'],v['total_counts']*1e6/m['total_counts']))
    require(allrows,'no verified upstream matrix results');rows=[]
    for g in GENES:
        for diet in ['HS','NS']:
            values=[r for r in allrows if r[:2]==(g,diet)];d=[r[2] for r in values];c=[r[3] for r in values]
            rows.append({'gene':g,'diet':diet,'measured_libraries':len(d),'median_detection':float(np.median(d)) if d else None,'min_detection':min(d) if d else None,'max_detection':max(d) if d else None,'median_library_cpm':float(np.median(c)) if c else None})
    expected_per_diet={diet:sum(SALT_TASKS[s['accession']][1]==diet for s in specs) for diet in ('HS','NS')}; incomplete=sum(r['measured_libraries']!=expected_per_diet[r['diet']] for r in rows)
    write_rows(out/'diet_descriptive.csv',rows);return {'tissue':t['tissue'],'expected_libraries':len(specs),'missing_libraries':missing,'incomplete_gene_diet_combinations':incomplete,'summary':rows,'note':'Unweighted library medians only; animal independence and cell type composition unverified. No p values, causal inference or cross-tissue pairing.'},'partial' if missing or incomplete else 'completed'

# Exact HTTPS hosts and read-only endpoints; no arbitrary redirects or private records.
def allowed(url):
    p=urlparse(url)
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443):return False
    if p.hostname=='proteomecentral.proteomexchange.org':return p.path=='/cgi/GetDataset' and bool(re.fullmatch(r'ID=PXD\d{6}&outputMode=XML',p.query))
    if p.hostname=='rest.uniprot.org':return p.path=='/uniprotkb/search' and bool(p.query)
    return False
class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):require(allowed(newurl),'unapproved redirect');return super().redirect_request(req,fp,code,msg,headers,newurl)
def public_get(url,limit=4*MB):
    require(allowed(url),'unapproved URL')
    for attempt in range(2):
        try:
            with build_opener(Redirect()).open(Request(url,headers={'User-Agent':'PublicResearchBatch/6.0 (bounded metadata)','Accept':'application/xml, text/tab-separated-values, */*'}),timeout=35) as r:
                require(allowed(r.geturl()),'unapproved final URL');raw=r.read(limit+1);require(0<len(raw)<=limit,'metadata byte limit');return raw,dict(r.headers)
        except (HTTPError,URLError,OSError) as e:
            if attempt or isinstance(e,HTTPError) and e.code not in {408,429,500,502,503,504}:raise Blocked(type(e).__name__+': '+str(e)[:160]) from e
            time.sleep(2)

def px_parse(raw,a):
    require(b'<!DOCTYPE' not in raw.upper() and b'<!ENTITY' not in raw.upper(),'unexpected XML declaration');root=ET.fromstring(raw);tag=lambda e:e.tag.rsplit('}',1)[-1];require(tag(root)=='ProteomeXchangeDataset','not ProteomeXchange XML');ids=[];titles=[];files=[];license=[]
    for x in root.iter():
        if tag(x)=='DatasetIdentifier':ids += [y.get('value','') for y in x.iter() if tag(y)=='cvParam']
        if tag(x)=='DatasetSummary' and x.get('title'):titles.append(x.get('title'))
        if tag(x)=='DatasetFile':files.append(x.get('name',''))
        if tag(x)=='cvParam' and 'license' in x.get('name','').lower():license.append(x.get('value',''))
    require(a in ids and len(titles)==1,'public XML project identity unavailable');return {'accession':a,'title':titles[0][:500],'listed_files':len(files),'file_extensions':dict(Counter(Path(x).suffix.lower() for x in files if x)),'license_metadata':sorted(set(v for v in license if v)),'note':'Public project announcement only; repository and reuse permission require review before processing abundance data.'}

def protein_map(genes):
    query='(reviewed:true) AND (organism_id:9606) AND ('+' OR '.join('gene_exact:'+g for g in genes)+')';url='https://rest.uniprot.org/uniprotkb/search?'+urlencode({'query':query,'fields':'accession,gene_primary','format':'tsv','size':500});raw,h=public_get(url);require(not h.get('Link') and not h.get('link'),'pagination requires review');rd=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t');require(rd.fieldnames==['Entry','Gene Names (primary)'],'unreviewed UniProt header');by=defaultdict(set)
    for r in rd:
        a,g=r['Entry'],r['Gene Names (primary)'];require(re.fullmatch(r'[A-Z0-9]{6,10}',a),'invalid accession');
        if g in genes:by[g].add(a)
    rows=[{'gene':g,'accessions':';'.join(sorted(by[g])),'status':'unique' if len(by[g])==1 else 'ambiguous' if by[g] else 'missing'} for g in genes];require(any(x['status']=='unique' for x in rows),'no exact reviewed mapping');return rows,{'source':url,'sha256':digest(raw),'uniprot_release':h.get('x-uniprot-release',h.get('X-UniProt-Release')),'note':'UniProtKB reviewed human exact primary gene matches. UniProt CC BY 4.0; mapping is not detection or activity.'}

def tmt_mapped(t,out):
    from openpyxl import load_workbook
    mapping,prov=protein_map(t['genes']);unique={x['gene']:x['accessions'] for x in mapping if x['status']=='unique'};raw=bounded(TMT_URL,96*MB);require(digest(raw)==v5.TMT_SHA,'reviewed TMT workbook changed');rows=[]
    with zipfile.ZipFile(io.BytesIO(raw)) as z:require(sum(x.file_size for x in z.infolist())<=512*MB and z.testzip() is None,'workbook integrity budget')
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    try:
        for ws in book.worksheets:
            if not re.fullmatch(r'(?:Table\s*)?S[23]',ws.title,re.I):continue
            ws.reset_dimensions();it=ws.iter_rows(values_only=True);next(it);head=next(it);require(len(head)==52 and all(isinstance(v,str) and v.strip() for v in head),'TMT header changed');hits=defaultdict(list);n=0
            for row in it:
                if not any(v is not None for v in row):continue
                n+=1;require(n<=20000 and len(row)==52,'TMT width/row limit');label=str(row[0] or '');tokens=set(re.findall(r'[A-Za-z0-9]+',label));numeric=sum(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x) for x in row[1:])
                for g,a in unique.items():
                    if a in tokens:hits[g].append(numeric)
            require(n>=1000,'TMT row count');
            for g in t['genes']:
                z=hits[g];rows.append({'sheet':ws.title,'gene':g,'accession':unique.get(g,''),'matched_rows':len(z),'numeric_columns_median':float(np.median(z)) if z else None})
    finally:book.close()
    require(len(rows)==2*len(t['genes']),'TMT sheets missing');write_rows(out/'mapped_protein_coverage.csv',rows);return {'mapping':mapping,'mapping_provenance':prov,'workbook_sha256':digest(raw),'source':TMT_URL,'rows':rows,'note':'Mapped exact protein accession tokens; protein groups/isoforms and response labels not validated. No abundance group tests, kinase activity, patient-level data or commercial use authorization.'}

def geo(t):
    a=t['accession'];raw=fetch(geo_url(a),8*MB);m=parse_soft(raw,a);return {'accession':a,'sample_count':m['sample_count'],'files':m['supplementary_files'],'pubmed_ids':m['pubmed_ids'],'sha256':digest(raw),'note':'Registered GSMs not independent animals or patients; inventory only.'}

def h460_retry(out):
    original=v5.fetch
    def widened(url,limit=2*MB):return original(url,32*MB if url==gsepath('GSE159151')+'suppl/GSE159151_RAW.tar' else limit)
    try:v5.fetch=widened;return v5.h460(out)
    finally:v5.fetch=original

def crc_schema():
    a='GSE132465';m=parse_soft(fetch(geo_url(a,True),16*MB),a);name=a+'_GEO_processed_CRC_10X_cell_annotation.txt.gz';require(name in m['supplementary_files'],'annotation missing');raw=fetch(gsepath(a)+'suppl/'+name,8*MB);rd=csv.reader(io.StringIO(gzread(raw,32*MB,require).decode('utf-8-sig')),delimiter='\t');head=next(rd);rows=[r for r in rd if r];require(len(rows)==63689 and len({len(r) for r in rows})==1,'annotation dimensions');w=len(rows[0]);head=['row_name']+head if w==len(head)+1 else head;require(len(head)==w,'annotation header mismatch');return {'sha256':digest(raw),'rows':len(rows),'column_schema':[{'column':re.sub(r'[^A-Za-z0-9_. -]','?',h)[:80],'unique_values':len({r[i] for r in rows}),'matches_registered_sample_titles':{r[i] for r in rows}==set(m['titles'].values())} for i,h in enumerate(head)],'note':'Only header and cardinality audit; no individual annotations exported. Select documented broad cell-type field before donor-level analysis.'}

TIERS={'precision':'paired_effect_precision','salt':'rat_library_matrix_qc','salt_group':'rat_library_descriptive','px_xml':'public_proteomics_metadata','protein_map':'reviewed_protein_identifier_mapping','tmt_mapped':'processed_protein_coverage','geo':'public_metadata','paper_retry':'public_source_availability','h460_retry':'exploratory_processed_count_statistics','crc_schema':'annotation_schema_diagnostic'}
def run(t,root,out):
    out.mkdir(parents=True,exist_ok=True);k=t['kind'];r={'id':t['id'],'kind':k,'task_sha256':task_hash(t),'status':'blocked','evidence_tier':'none','metrics':{}}
    try:
        status='completed'
        if k=='precision':m=precision(t,root,out)
        elif k=='salt':
            m=salt(t);status='partial' if any(x['status'] in {'missing','ambiguous_symbol'} for x in m['candidates'].values()) else 'completed'
        elif k=='salt_group':m,status=salt_group(t,root,out)
        elif k=='px_xml':
            url='https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID='+t['accession']+'&outputMode=XML';raw,_=public_get(url);m=px_parse(raw,t['accession']);m.update(source=url,sha256=digest(raw))
        elif k=='protein_map':
            rows,m=protein_map(t['genes']);m['mappings']=rows;write_rows(out/'protein_mapping.csv',rows);status='partial' if any(x['status']!='unique' for x in rows) else 'completed'
        elif k=='tmt_mapped':m=tmt_mapped(t,out)
        elif k=='geo':m=geo(t)
        elif k=='paper_retry':
            m=v5.paper(next(x for x in v5.registry() if x['id']==t['target']));status='partial' if not m['explicit_availability_sections'] and not m['supplementary_table_names'] else 'completed'
        elif k=='h460_retry':m=h460_retry(out)
        else:m=crc_schema()
        r.update(status=status,metrics=m,evidence_tier=TIERS[k])
    except (Blocked,ValueError,OSError,KeyError,IndexError,RuntimeError,ET.ParseError,zipfile.BadZipFile) as e:r['reason']=type(e).__name__+': '+str(e)[:200]
    except Exception as e:r.update(status='failed',reason=type(e).__name__+': '+str(e)[:200])
    (out/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({x:r.get(x) for x in ('id','status','evidence_tier','reason')}));return r

def group(t):return 'reuse' if t['kind']=='precision' else 'salt' if t['kind']=='salt' else 'dependent' if t['kind']=='salt_group' else 'network'
def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);q=s.add_parser('plan');q.add_argument('--group',choices=['reuse','salt','dependent','network'],required=True);q=s.add_parser('run');q.add_argument('--id',required=True);q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);q=s.add_parser('collect');q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);a=p.parse_args();ts=registry()
    if a.cmd=='plan':print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in ts if group(t)==a.group]},separators=(',',':')));return 0
    if a.cmd=='run':return int(run(next(t for t in ts if t['id']==a.id),a.input,a.out)['status']=='failed')
    counts=v5.collect(ts,a.input,a.out);md=a.out/'summary.md';md.write_text(md.read_text().replace('V5 public research batch','V6 public research batch'));return int(counts['failed']>0 or counts['missing_or_invalid']>0)
if __name__=='__main__':sys.exit(main())
