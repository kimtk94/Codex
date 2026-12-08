"""V5: cross-cohort evidence, public omics readiness and bounded analyses.
No private data, sample-level abundance, contact fields, or customer links exported.
"""
import argparse,csv,io,json,math,re,sys,tarfile,zipfile,time
from collections import Counter,defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode,urlparse
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
from xml.etree import ElementTree as ET
import numpy as np
from scipy.stats import spearmanr,ttest_ind
from engine import require,Blocked,bh,fetch,parse_soft,geo_url
from advance import task_hash,registry as v4_registry,gsepath
from matrix_qc import gzread
from interpretation import load_parent,write_rows,PARENT_STATS_SHA
from followup import annotation,digest,bounded,TMT_URL
ROOT=Path(__file__).resolve().parent
MB=1024*1024
V4_STATS={'GSE125989':'390b7d91be1eb0f884331ac8a94579dbd473648b36e2972b8208e85e2c4ac4df','GSE43837':'c61b25d06b0680ae69734b8f1bd71ac0270b1f21f3788728ae122751fe8421a3'}
V4_ARRAY_N={'GSE125989':(32,12372,True),'GSE43837':(38,20447,False)}
HGNC_SHA='0fd8505574e0622efff5b584adf858125d7cb4a43370617b7e3ca4f8082beb94'
H460_SHA='b534c8545e145864c2e5ffc56f406eba27eeab34158c77371b072ade43576032'
TMT_SHA='8f3d20a9c708a7e7df5298b50c91b8b08c7a5eb7f55aefc215854af9a4edc7e4'
KINDS={'cross','panel','sparse_summary','crc_composition','h460','tmt','as_aggregate','paper','proteome','metabolome'}
REUSE={'cross','panel','sparse_summary','as_aggregate'}

def registry():
    d=json.loads((ROOT/'extension_registry.json').read_text());ts=d['tasks'];require(d['schema_version']==1 and 0<len(ts)<=64,'registry limit')
    ids=set()
    for t in ts:
        require(re.fullmatch(r'[a-z0-9-]{1,64}',t['id']) and t['id'] not in ids and t['kind'] in KINDS,'invalid/duplicate task');ids.add(t['id'])
        k=t['kind']
        if k=='cross':require(t['accession'] in V4_STATS,'unreviewed comparison')
        if k=='panel':require(3<=len(t['genes'])<=30 and len(t['genes'])==len(set(t['genes'])) and all(re.fullmatch(r'[A-Z0-9-]+',x) for x in t['genes']),'invalid gene panel')
        if k=='sparse_summary':require(t['series'] in {'GSE235315','GSE295706'},'unreviewed series')
        if k=='paper':require(('pmcid' in t) != ('doi' in t) and (re.fullmatch(r'PMC\d+',t['pmcid']) if 'pmcid' in t else re.fullmatch(r'10\.\d{4,9}/[^\s]+',t['doi'])),'invalid publication ID')
        if k=='proteome':require(re.fullmatch(r'PXD\d{6}',t['accession']),'invalid PXD')
        if k=='metabolome':require(re.fullmatch(r'ST\d{6}',t['accession']),'invalid study ID')
    return ts

def v4_result(root,id):
    t=next((t for t in v4_registry() if t['id']==id),None);require(t is not None,'unregistered V4 task')
    d=root/'v4'/'collected'/('v4-result-'+id);r=json.loads((d/'result.json').read_text())
    require(r['id']==id and r['task_sha256']==task_hash(t) and r['kind']==t['kind'] and r['status']=='completed','V4 evidence gate: '+id)
    return r,d

def external(root,a):
    r,d=v4_result(root,a.lower()+'-array');m=r['metrics'];n,count,paired=V4_ARRAY_N[a];raw=(d/'gene_statistics.csv').read_bytes()
    require(m['accession']==a and m['samples']==n and m['tested_genes']==count and m['paired'] is paired and m['gene_statistics_sha256']==V4_STATS[a]==digest(raw),'external source mismatch')
    out={}
    for x in csv.DictReader(io.StringIO(raw.decode())):
        s=x['symbol'];v=[float(x[f]) for f in ['mean_log2_difference','standardized_effect','p','fdr']]
        require(s and s not in out and all(map(math.isfinite,v)) and 0<=v[2]<=1 and 0<=v[3]<=1,'invalid external statistic')
        out[s]=dict(delta=v[0],effect=v[1],p=v[2],fdr=v[3])
    require(len(out)==count,'external row count mismatch')
    require(all(math.isclose(q,x['fdr'],rel_tol=1e-6,abs_tol=1e-12) for q,x in zip(bh([v['p'] for v in out.values()]),out.values())),'external BH mismatch')
    return out,m

def joint_rows(a,b):
    """Conservative directional conjunction: both effects same direction and both non-null.
    max(two-sided p) is conservative; BY controls FDR under arbitrary dependence.
    This does not pool effect sizes or prove cohort independence.
    """
    rows=[]
    for s in sorted(set(a)&set(b)):
        x,y=a[s],b[s];same=x['delta']*y['delta']>0
        rows.append(dict(symbol=s,primary_delta=x['delta'],external_delta=y['delta'],primary_effect=x['effect'],external_effect=y['effect'],primary_p=x['p'],external_p=y['p'],primary_fdr=x['fdr'],external_fdr=y['fdr'],same_direction=same,conjunction_p=max(x['p'],y['p']) if same else 1.0))
    require(rows,'no shared genes');qs=bh([r['conjunction_p'] for r in rows]);harmonic=math.fsum(1/i for i in range(1,len(rows)+1))
    for r,q in zip(rows,qs):r['conjunction_bh']=q;r['conjunction_by']=min(1.,q*harmonic)
    return rows

def joint(root,a):
    parent,sha=load_parent(root/'parent');mapping,ann=annotation(root/'annotations','hgnc');require(ann['derived_sha256']==HGNC_SHA,'HGNC snapshot differs')
    base={mapping[g]:dict(delta=x['mean_difference'],effect=x['dz'],p=x['p'],fdr=x['fdr']) for g,x in parent.items() if g in mapping};require(len(base)>=.8*len(parent),'insufficient parent mapping')
    ext,m=external(root,a);rows=joint_rows(base,ext);require(len(rows)>=5000,'insufficient shared universe')
    metrics={'accession':a,'common_genes':len(rows),'parent_genes':len(parent),'mapped_parent_genes':len(base),'external_genes':len(ext),'same_direction':sum(r['same_direction'] for r in rows),'both_cohort_fdr_lt_05':sum(r['same_direction'] and r['primary_fdr']<.05 and r['external_fdr']<.05 for r in rows),'parent_sha256':sha,'external_sha256':m['gene_statistics_sha256'],'hgnc_sha256':HGNC_SHA,'effect_rank_spearman':float(spearmanr([r['primary_effect'] for r in rows],[r['external_effect'] for r in rows]).statistic),'cohort_limits':m['limitations']}
    if a=='GSE125989':metrics.update(conjunction_bh_lt_05=sum(r['conjunction_bh']<.05 for r in rows),conjunction_by_lt_05=sum(r['conjunction_by']<.05 for r in rows),note='Exploratory conjunction on shared measured genes; provenance/overlap review still required. No pooled effect or clinical claim.')
    else:
        metrics['note']='Unpaired epithelial HER2 data with center/year confounding. Descriptive rank and direction sensitivity only; no conjunction inference.'
        for r in rows:
            for k in ('conjunction_p','conjunction_bh','conjunction_by'):r.pop(k)
    return rows,metrics

def cross_task(t,root,out):
    rows,m=joint(root,t['accession']);write_rows(out/'cross_cohort.csv',rows);return m

def panel_task(t,root,out):
    rows,m=joint(root,'GSE125989');by={r['symbol']:r for r in rows};matched=[by[g] for g in t['genes'] if g in by];require(len(matched)>=max(3,math.ceil(len(t['genes'])/2)),'insufficient panel coverage');write_rows(out/'panel.csv',matched)
    return {'requested':len(t['genes']),'measured':len(matched),'missing_genes':[g for g in t['genes'] if g not in by],'same_direction':sum(r['same_direction'] for r in matched),'both_cohort_fdr_lt_05':sum(r['same_direction'] and r['primary_fdr']<.05 and r['external_fdr']<.05 for r in matched),'conjunction_bh_lt_05':sum(r['conjunction_bh']<.05 for r in matched),'conjunction_by_lt_05':sum(r['conjunction_by']<.05 for r in matched),'genes':matched,'common_universe':m['common_genes'],'parent_sha256':m['parent_sha256'],'external_sha256':m['external_sha256'],'note':'Panel inherits genome-wide conjunction adjustment; no panel-specific significance fishing.'}

def sparse_summary(t,root,out):
    s=t['series'];ts=[x for x in v4_registry() if x['kind']=='sparse' and x['series']==s];require(len(ts)==(7 if s=='GSE235315' else 6),'unexpected library registry');all_rows=[];stats=[]
    for x in ts:
        r,_=v4_result(root,x['id']);m=r['metrics'];require(m['series']==s and m['accession']==x['accession'] and m['hgnc_sha256']==HGNC_SHA and m['barcodes']>0 and m['total_counts']>0,'invalid sparse evidence')
        for g,z in m['resolved_candidates'].items():
            if z['status']!='measured':continue
            require(0<=z['detected']<=m['barcodes'] and 0<=z['counts']<=m['total_counts'],'invalid count metrics');all_rows.append({'gene':g,'library':m['accession'],'detected_fraction':z['detected']/m['barcodes'],'counts_per_million_total':z['counts']*1e6/m['total_counts']})
        stats.append({'library':m['accession'],'barcodes':m['barcodes'],'median_counts':m['median_counts_per_barcode'],'median_features':m['median_detected_features_per_barcode']})
    gene_summary=[]
    for g in sorted({z['gene'] for z in all_rows}):
        z=[x for x in all_rows if x['gene']==g];v=[x['detected_fraction'] for x in z];cp=[x['counts_per_million_total'] for x in z];gene_summary.append({'gene':g,'measured_libraries':len(z),'missing_libraries':len(ts)-len(z),'detectable_libraries':sum(x>0 for x in v),'median_detection_fraction':float(np.median(v)),'min_detection_fraction':min(v),'max_detection_fraction':max(v),'median_cpm_total':float(np.median(cp))})
    write_rows(out/'library_qc.csv',stats);write_rows(out/'marker_summary.csv',gene_summary)
    return {'series':s,'libraries':len(ts),'barcode_total_descriptive':sum(x['barcodes'] for x in stats),'candidate_summary':gene_summary,'note':'Library-level summaries only; repeat libraries may share a donor, counts are not a cell-composition estimate. No group significance tests or spatial inference.'}

def crc_composition(out):
    a='GSE132465';r=fetch(geo_url(a,True),16*MB);meta=parse_soft(r,a);require(len(meta['titles'])==33 and len(meta['sample_ids'])==33,'sample metadata incomplete')
    titles=set(meta['titles'].values());require(all(re.fullmatch(r'SMC\d{2}-[TN]',x) for x in titles) and sum(x.endswith('-T') for x in titles)==23 and sum(x.endswith('-N') for x in titles)==10,'CRC sample design mismatch')
    name=a+'_GEO_processed_CRC_10X_cell_annotation.txt.gz';require(name in meta['supplementary_files'],'annotation missing');url=gsepath(a)+'suppl/'+name;raw=fetch(url,8*MB);txt=gzread(raw,32*MB,require).decode('utf-8-sig');rd=csv.reader(io.StringIO(txt),delimiter='\t');head=next(rd);rows=[x for x in rd if x];require(len(rows)==63689,'cell count mismatch')
    # R write.table may omit the row-name header; allow only a consistent extra first field.
    widths={len(x) for x in rows};require(len(widths)==1,'annotation width mismatch');w=widths.pop()
    if w==len(head)+1:head=['row_name']+head
    require(w==len(head),'annotation header mismatch');norm=[re.sub(r'[^a-z0-9]','',x.lower()) for x in head]
    # Only accept an explicit, exact sample identifier column, not a substring of a barcode.
    sample_cols=[i for i in range(w) if {x[i] for x in rows}==titles];require(len(sample_cols)==1,'no unique explicit sample ID column')
    celltype_cols=[i for i,n in enumerate(norm) if n in {'celltype','globalcelltype','celltypeglobal','celltypebroad','celltypelevel1','majorcelltype','cellclass','class'} and 2<=len({x[i] for x in rows})<=40];require(len(celltype_cols)==1,'unique reviewed broad cell-type column unavailable')
    sc,cc=sample_cols[0],celltype_cols[0];counts=Counter((x[sc],x[cc]) for x in rows);totals=Counter(x[sc] for x in rows);types=sorted({x[cc] for x in rows});require(all(re.fullmatch(r'[A-Za-z0-9 _+./()-]{1,60}',t) for t in types),'unreviewed cell type label')
    pairs=sorted({x[:-2] for x in titles if x.endswith('-N') and x[:-2]+'-T' in titles});require(len(pairs)==10,'matched normal-tumor pairs unavailable')
    results=[]
    for typ in types:
        d=[counts[p+'-T',typ]/totals[p+'-T']-counts[p+'-N',typ]/totals[p+'-N'] for p in pairs];results.append({'cell_type':typ,'paired_patients':len(pairs),'mean_paired_fraction_difference':float(np.mean(d)),'median_paired_fraction_difference':float(np.median(d)),'positive_pairs':sum(x>0 for x in d),'negative_pairs':sum(x<0 for x in d)})
    write_rows(out/'paired_composition.csv',results);return {'source':url,'source_sha256':digest(raw),'cells':len(rows),'samples':len(titles),'matched_patients':len(pairs),'broad_types':len(types),'note':'Published cell annotations; patient-level paired descriptive fractions only, not spatial localization or BMI-specific results.'}

def parse_h460_count(raw):
    rows=[x for x in csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t') if x];require(len(rows)>=101 and all(len(x)==2 for x in rows),'invalid H460 table')
    header=rows.pop(0);require(not re.fullmatch(r'\d+',header[1]),'ambiguous header');require(all(x[0].strip() and re.fullmatch(r'\d{1,12}',x[1]) for x in rows),'unreviewed count fields')
    keys=[x[0].strip() for x in rows];n=Counter(keys);return keys,{x[0].strip():int(x[1]) for x in rows if n[x[0].strip()]==1},sum(v for v in n.values() if v>1)

def h460(out):
    a='GSE159151';meta=parse_soft(fetch(geo_url(a,True),8*MB),a);expected={f'GSM{4820420+i}':f'Gln {"depletion" if i<3 else "repletion"} (rep{i%3+1})' for i in range(6)};require(meta['titles']==expected and set(meta['sample_ids'])==set(expected),'live H460 sample design mismatch')
    name=a+'_RAW.tar';require(name in meta['supplementary_files'],'count archive missing');url=gsepath(a)+'suppl/'+name;raw=fetch(url,8*MB);require(digest(raw)==H460_SHA,'reviewed count archive changed');data={};keys=None;dups=None
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as z:
        for member in z:
            if not member.isfile():continue
            found=re.fullmatch(r'(GSM\d+)_[A-Za-z0-9_.-]+\.txt\.gz',Path(member.name).name);require(found and found[1] in expected and found[1] not in data and member.size<=2*MB,'unreviewed count member');k,vals,d=parse_h460_count(gzread(z.extractfile(member).read(member.size+1),12*MB,require));require(len(k)==25737,'unexpected count rows')
            if keys is None:keys=k;dups=d
            require(keys==k and dups==d,'count row identity differs');data[found[1]]=vals
    require(set(data)==set(expected),'six sample files missing');ids=sorted(data[next(iter(expected))]);require(len(ids)>20000 and all(set(x)==set(ids) for x in data.values()),'unique feature coverage mismatch')
    c=np.array([[data[s][g] for s in expected] for g in ids],dtype=float);libs=c.sum(axis=0);require(all(libs>0),'empty retained library');x=np.log2((c+.5)/(libs+1)*1e6);a1=x[:,:3];a0=x[:,3:];d=a1.mean(axis=1)-a0.mean(axis=1);p=ttest_ind(a1,a0,axis=1,equal_var=False).pvalue;ok=np.isfinite(p)&(c.sum(axis=1)>=10);rows=[{'feature':ids[i],'mean_log2cpm_difference_depleted_minus_replete':float(d[i]),'p':float(p[i])} for i in np.flatnonzero(ok)];require(len(rows)>1000,'insufficient testable rows')
    for r,q in zip(rows,bh([x['p'] for x in rows])):r['bh_fdr']=q
    write_rows(out/'feature_statistics.csv',rows);return {'source':url,'sha256':digest(raw),'samples':[3,3],'total_rows_per_file':len(keys),'excluded_duplicate_rows_per_file':dups,'retained_unique_features':len(ids),'tested_features':len(rows),'bh_fdr_lt_05':sum(r['bh_fdr']<.05 for r in rows),'note':'Exploratory Welch test of log2 CPM on retained unique features, not DESeq2 or count-model inference. All ambiguous duplicate keys excluded, no inferred gene mapping. Replicate independence not independently established; not patient evidence.'}

def tmt(out):
    from openpyxl import load_workbook
    raw=bounded(TMT_URL,96*MB);require(digest(raw)==TMT_SHA,'reviewed workbook changed')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:require(sum(x.file_size for x in z.infolist())<=512*MB and z.testzip() is None,'workbook integrity budget')
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True);results=[]
    candidates=['AURKB','AURKA','MKI67','TOP2A','CDK1','CCNB1','BUB1','PCNA','MCM2','MCM6','Q96GD4']
    try:
        for ws in book.worksheets:
            if not re.fullmatch(r'(?:Table\s*)?S[23]',ws.title,re.I):continue
            ws.reset_dimensions();it=ws.iter_rows(values_only=True);next(it);head=next(it);require(len(head)==52 and all(isinstance(v,str) and v.strip() for v in head),'TMT header changed')
            n=0;num=0;miss=0;hits=defaultdict(list)
            for row in it:
                if not any(v is not None for v in row):continue
                n+=1;require(n<=20000 and len(row)==len(head),'unexpected workbook width');numeric=sum(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) for v in row[1:]);num+=numeric;miss+=sum(v is None for v in row[1:]);label=str(row[0] or '')
                for g in candidates:
                    if re.search(r'(?<![A-Za-z0-9])'+g+r'(?![A-Za-z0-9])',label):hits[g].append(numeric)
            require(n>=1000,'unexpected feature count');results.append({'sheet':ws.title,'rows':n,'numeric_fraction':num/(n*51),'empty_fraction':miss/(n*51),'candidate_coverage':[{ 'identifier':g,'matching_rows':len(hits[g]),'median_numeric_columns':float(np.median(hits[g])) if hits[g] else None} for g in candidates]})
    finally:book.close()
    require(len(results)==2,'reviewed proteomics sheets missing');return {'source':TMT_URL,'sha256':digest(raw),'sheets':results,'note':'Exact tokens in first annotation field only, no inferred identifier mapping. Numeric coverage is not sample count or kinase activity. Treatment response and pairing not verified; no group test.'}

def as_aggregate():
    # Explicit published summary values; do not reconstruct sample-level significance.
    rows=[('FBLN1',2.055,20.22,30.35),('VWF',2.926,2222.,11193.),('CFHR2',3.052,44.77,100.42),('LYZ',3.149,77.28,86.75)]
    return {'source':'https://pmc.ncbi.nlm.nih.gov/articles/PMC12213980/','proteins':[{'symbol':g,'published_lcms_fold':f,'lcms_log2_fold':math.log2(f),'published_elisa_mean_control_ng_ml':c,'published_elisa_mean_as_ng_ml':a,'elisa_ratio_of_means':a/c,'elisa_log2_ratio':math.log2(a/c)} for g,f,c,a in rows],'note':'Published serum-derived EV measurements, two assay types. Ratio of means only; not a new significance test, not whole-serum protein levels or independent validation.'}

# Network adapter permits only documented, public repository metadata/processed tables.
def allowed(url):
    p=urlparse(url)
    if p.scheme!='https' or p.port not in (None,443) or p.username or p.password:return False
    if p.hostname=='www.ebi.ac.uk':return bool(re.fullmatch(r'/europepmc/webservices/rest/(?:search|PMC\d+/fullTextXML)',p.path))
    if p.hostname=='proteomecentral.proteomexchange.org':return p.path in {'/cgi/GetDataset','/ui'} and bool(re.fullmatch(r'(?:ID|pxid)=PXD\d{6}(?:-\d+)?',p.query))
    if p.hostname=='www.metabolomicsworkbench.org':return bool(re.fullmatch(r'/rest/study/study_id/ST\d{6}/(?:summary|metabolites|datatable/txt)',p.path)) and not p.query
    return False
class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):require(allowed(newurl),'unapproved public source redirect');return super().redirect_request(req,fp,code,msg,headers,newurl)
def get(url,limit=8*MB):
    require(allowed(url),'unapproved public source')
    for attempt in range(2):
        try:
            with build_opener(Redirect()).open(Request(url,headers={'User-Agent':'PublicResearchBatch/5.0 (bounded academic research metadata)'}),timeout=35) as r:
                require(allowed(r.geturl()),'unapproved final URL');data=r.read(limit+1)
            require(0<len(data)<=limit,'empty/excessive public response');return data
        except (HTTPError,URLError,OSError) as e:
            if attempt or isinstance(e,HTTPError) and e.code not in (408,429,500,502,503,504):raise Blocked(type(e).__name__+': '+str(e)[:180]) from e
            time.sleep(2)

def paper(t):
    pmc=t.get('pmcid');base='https://www.ebi.ac.uk/europepmc/webservices/rest/'
    if not pmc:
        doi=t['doi'];raw=get(base+'search?'+urlencode({'query':f'DOI:"{doi}"','format':'json','pageSize':5}),2*MB);d=json.loads(raw);matches={x.get('pmcid') for x in d.get('resultList',{}).get('result',[]) if str(x.get('doi') or '').lower()==doi.lower() and re.fullmatch(r'PMC\d+',str(x.get('pmcid') or ''))};require(len(matches)==1,'no unique open full-text identifier');pmc=matches.pop()
    url=base+pmc+'/fullTextXML';raw=get(url,16*MB);require(b'<!ENTITY' not in raw.upper(),'XML entities unsupported');root=ET.fromstring(raw);ids={''.join(x.itertext()).strip() for x in root.findall('.//article-id') if x.get('pub-id-type') in {'pmc','pmcid'}};require(pmc in ids or pmc[3:] in ids,'article identity mismatch')
    if 'doi' in t:require(t['doi'].lower() in {''.join(x.itertext()).strip().lower() for x in root.findall('.//article-id') if x.get('pub-id-type')=='doi'},'DOI mismatch')
    sections=[]
    for x in root.iter():
        if x.tag not in {'sec','notes','custom-meta'}:continue
        title=x.findtext('title','')+' '+x.findtext('meta-name','');kind=x.get('sec-type','')+' '+x.get('notes-type','');
        if 'data-availability' in kind.lower() or re.search(r'data (?:and code )?(?:availability|sharing)|availability of data',title,re.I):sections.append(' '.join(x.itertext()))
    text=' '.join(sections);acc=sorted(set(re.findall(r'\b(?:GSE\d+|GSM\d+|PRJNA\d+|PRJEB\d+|SRP\d+|ERP\d+|PXD\d+|PDC\d+|MTBLS\d+|ST\d{6,}|phs\d+(?:\.v\d+\.p\d+)?)\b',text)))
    attachments=[]
    for x in root.findall('.//supplementary-material'):
        for y in x.iter():
            for k,v in y.attrib.items():
                if k.endswith('href') and re.fullmatch(r'[A-Za-z0-9_.-]+\.(?:xlsx|xls|csv|tsv|zip)',v,re.I):attachments.append(v)
    return {'pmcid':pmc,'source_url':url,'source_sha256':digest(raw),'explicit_availability_sections':len(sections),'explicit_accessions':acc,'controlled_or_request_language':bool(re.search(r'controlled access|upon (?:reasonable )?request|on request|restricted access',text,re.I)),'supplementary_table_names':sorted(set(attachments))[:50],'note':'Metadata and explicitly linked supplement names only. No assumption that listed files are accessible, suitable or licensed for commercial use.'}

class TableText(HTMLParser):
    def __init__(self):super().__init__();self.in_cell=False;self.parts=[];self.cells=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('td','th'):self.in_cell=True;self.parts=[]
    def handle_data(self,data):
        if self.in_cell:self.parts.append(data)
    def handle_endtag(self,tag):
        if tag in ('td','th') and self.in_cell:self.cells.append(' '.join(' '.join(self.parts).split()));self.in_cell=False

def proteome(t):
    a=t['accession'];url='https://proteomecentral.proteomexchange.org/cgi/GetDataset?ID='+a;raw=get(url,4*MB);html=raw.decode('utf-8','replace');require(a in html and 'Dataset' in html,'project identity unavailable');p=TableText();p.feed(html);labels={}
    for i,x in enumerate(p.cells[:-1]):
        if x in {'Title','HostingRepository','Hosting Repository','AnnounceDate','Announce Date','ReviewLevel','Review Level','RepositorySupport','Repository Support','DatasetOrigin','Dataset Origin'}:labels[x]=p.cells[i+1][:300]
    require(labels.get('Title') and any(k in labels for k in ['HostingRepository','Hosting Repository']),'public repository schema unrecognized');return {'accession':a,'topic':t['topic'],'source':url,'sha256':digest(raw),'metadata':labels,'note':'Public dataset record only; processed files and reuse rights need review; no independent proteomic validation claimed.'}

def data_records(v):
    if isinstance(v,list):
        for x in v:yield from data_records(x)
    elif isinstance(v,dict):
        if any(k in v for k in ('study_id','study_title','metabolite_name','metabolite_id')):yield v
        else:
            for x in v.values():yield from data_records(x)

def table_qc(raw):
    # No implicit row/column orientation or sample-group assignment.
    text=raw.decode('utf-8-sig');rd=csv.reader(io.StringIO(text),delimiter='\t');rows=[r for r in rd if r and any(v.strip() for v in r)];require(len(rows)>=3,'empty or unrecognized processed table')
    header=rows[0];require(len(header)>=3 and len(header)<=5000 and header[0].strip().lower().replace(' ','_') in {'metabolite','metabolite_name','metabolite_id','compound','compound_name','feature','feature_id'},'unreviewed processed table header')
    require(len(set(header[1:]))==len(header)-1 and all(header[1:]),'ambiguous measurement columns');ids=set();numeric=missing=0
    for r in rows[1:]:
        require(len(r)==len(header) and r[0] and r[0] not in ids,'duplicate feature or malformed measurement row');ids.add(r[0]);require(len(ids)<=100000,'feature limit')
        for x in r[1:]:
            if x.strip().lower() in {'','na','n/a','nan','null'}:missing+=1;continue
            try:y=float(x)
            except ValueError:raise Blocked('non-numeric processed value; manual format review')
            require(math.isfinite(y),'nonfinite processed value');numeric+=1
    return {'features':len(ids),'measurement_columns':len(header)-1,'numeric_values':numeric,'missing_values':missing,'missing_fraction':missing/max(1,numeric+missing)}

def metabolome(t):
    a=t['accession'];base=f'https://www.metabolomicsworkbench.org/rest/study/study_id/{a}/';raw=get(base+'summary',2*MB);summary=[x for x in data_records(json.loads(raw)) if x.get('study_id')==a and x.get('study_title')];require(len(summary)==1,'unique study metadata unavailable');s=summary[0];license=str(s.get('license','')).strip();result={'accession':a,'topic':t['topic'],'title':s['study_title'],'species':s.get('species',s.get('subject_species')),'analysis_type':s.get('analysis_type'),'number_of_samples':s.get('number_of_samples'),'license':license,'source':base+'summary','sha256':digest(raw),'analysis_status':'not_run','note':'Study metadata; not a clinical comparison or independent replication.'}
    # No commercial analysis on a noncommercial/unknown license. Do not export raw values even on allowed license.
    if not re.fullmatch(r'(?:CC0(?: 1\.0)?|CC BY(?: 4\.0| 3\.0)?|CC-BY-4\.0)',license,re.I):result.update(analysis_status='license_review_required');return result,'partial'
    try:
        m=get(base+'metabolites',16*MB);rec=list(data_records(json.loads(m)));result['metabolite_records']=len(rec);result['metabolite_metadata_sha256']=digest(m);d=get(base+'datatable/txt',48*MB);result.update(table_qc(d));result.update(table_sha256=digest(d),analysis_status='processed_table_qc');return result,'completed'
    except (Blocked,OSError,ValueError,KeyError) as e:result.update(analysis_status='blocked',reason=str(e)[:200]);return result,'partial'

TIERS={'cross':'cross_cohort_aggregate_statistics','panel':'cross_cohort_panel_conjunction','sparse_summary':'library_marker_summary','crc_composition':'patient_paired_annotation_descriptive','h460':'exploratory_processed_count_statistics','tmt':'processed_proteomics_coverage','as_aggregate':'published_aggregate_calculation','paper':'public_source_availability','proteome':'public_proteomics_metadata','metabolome':'public_metabolomics_metadata_or_qc'}
def run(t,root,out):
    out.mkdir(parents=True,exist_ok=True);k=t['kind'];r={'id':t['id'],'kind':k,'task_sha256':task_hash(t),'status':'blocked','evidence_tier':'none','metrics':{}}
    try:
        status='completed'
        if k=='metabolome':m,status=metabolome(t)
        else:m=cross_task(t,root,out) if k=='cross' else panel_task(t,root,out) if k=='panel' else sparse_summary(t,root,out) if k=='sparse_summary' else crc_composition(out) if k=='crc_composition' else h460(out) if k=='h460' else tmt(out) if k=='tmt' else as_aggregate() if k=='as_aggregate' else paper(t) if k=='paper' else proteome(t)
        if k=='paper' and not m['explicit_availability_sections'] and not m['supplementary_table_names']:status='partial'
        r.update(status=status,evidence_tier=TIERS[k],metrics=m)
    except (Blocked,ValueError,OSError,KeyError,IndexError,RuntimeError,tarfile.TarError,zipfile.BadZipFile) as e:r['reason']=type(e).__name__+': '+str(e)[:250]
    except Exception as e:r.update(status='failed',reason=type(e).__name__+': '+str(e)[:250])
    (out/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({k:r.get(k) for k in ('id','status','evidence_tier','reason')}));return r

def collect(tasks,root,out):
    out.mkdir(parents=True,exist_ok=True);by=defaultdict(list)
    for p in root.rglob('result.json'):
        try:r=json.loads(p.read_text());by[r['id']].append(r)
        except (ValueError,KeyError):continue
    res=[]
    for t in tasks:
        c=by[t['id']];valid=len(c)==1 and c[0].get('task_sha256')==task_hash(t) and c[0].get('kind')==t['kind'] and c[0].get('status') in {'completed','partial','blocked','failed'};res.append(c[0] if valid else {'id':t['id'],'kind':t['kind'],'status':'missing_or_invalid','evidence_tier':'none','reason':'Missing, duplicate, stale or incompatible result'})
    counts=Counter(r['status'] for r in res);summary={'registered':len(tasks),'valid_results':len(tasks)-counts['missing_or_invalid'],'status_counts':dict(counts),'evidence_tiers':dict(Counter(r['evidence_tier'] for r in res)),'review_ids':[r['id'] for r in res if r['status']!='completed'],'results':res};(out/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n');(out/'summary.md').write_text('# V5 public research batch\n\n'+str(dict(counts))+'\n\n| Task | Status | Evidence tier |\n|---|---|---|\n'+'\n'.join(f"| {r['id']} | {r['status']} | {r['evidence_tier']} |" for r in res)+'\n\nAdapter completion is not scientific validation or commercial reuse permission.\n');return counts

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);q=s.add_parser('plan');q.add_argument('--group',choices=['reuse','network'],required=True);q=s.add_parser('run');q.add_argument('--id',required=True);q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);q=s.add_parser('collect');q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);a=p.parse_args();ts=registry()
    if a.cmd=='plan':print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in ts if (t['kind'] in REUSE)==(a.group=='reuse')]},separators=(',',':')));return 0
    if a.cmd=='run':return int(run(next(t for t in ts if t['id']==a.id),a.input,a.out)['status']=='failed')
    c=collect(ts,a.input,a.out);return int(c['failed']>0 or c['missing_or_invalid']>0)
if __name__=='__main__':sys.exit(main())
