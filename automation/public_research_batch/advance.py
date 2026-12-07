"""V4: independent cohort direction tests and new public matrix audits.
Only aggregate statistics leave runners. Missing identifiers and donors are not zeros.
"""
import argparse,csv,gzip,hashlib,io,json,math,re,sys,tarfile,zipfile
from collections import Counter,defaultdict
from pathlib import Path
from urllib.parse import urlencode
import numpy as np
from scipy.stats import ttest_1samp,ttest_ind,spearmanr
from scipy.io import mmread
from engine import fetch,require,Blocked,parse_soft,geo_url,bh
from matrix_qc import sample_files,sample_html_files,unpack_spatial,gzread,qc_10x,MAX_ARCHIVE,MAX_MATRIX
from followup import annotation,bounded,paper_data,TMT_URL,digest,panels
from interpretation import load_parent,write_rows
ROOT=Path(__file__).resolve().parent
MB=1024*1024
ARRAY={'GSE125989':('GPL571',32,True),'GSE43837':('GPL1352',38,False)}
GENE=re.compile(r'[A-Z0-9][A-Z0-9.-]*')

def registry():
    tasks=json.loads((ROOT/'advance_registry.json').read_text())['tasks']; ids=[t['id'] for t in tasks]
    require(0<len(tasks)<=64 and len(set(ids))==len(ids) and all(re.fullmatch(r'[a-z0-9-]+',i) for i in ids),'invalid registry')
    require(all(t['kind'] in {'array','panel','sparse','geo','crc_annotation','format','tmt_header','paper'} for t in tasks),'unsupported task kind')
    return tasks

def task_hash(t):return digest(json.dumps(t,sort_keys=True,separators=(',',':')).encode())
def gsepath(a):return f'https://ftp.ncbi.nlm.nih.gov/geo/series/{a[:-3]}nnn/{a}/'
def sample_url(a,full=False,html=False):return 'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?'+urlencode({'acc':a,'targ':'self','form':'html' if html else 'text','view':'full' if full else 'brief'})
def fields(raw):
    d=defaultdict(list)
    for line in raw.decode('utf-8','replace').splitlines():
        if line.startswith('!') and ' = ' in line:
            k,v=line.split(' = ',1);d[k].append(v.strip())
    return d

def parse_series_matrix(raw,accession):
    platform,n,paired=ARRAY[accession]; data=raw.decode('utf-8-sig'); reader=csv.reader(io.StringIO(data),delimiter='\t'); md=defaultdict(list); table=False; head=None; genes=[]; vals=[]; seen=set(); ended=False
    for row in reader:
        if not row:continue
        if row[0]=='!series_matrix_table_begin':table=True;continue
        if row[0]=='!series_matrix_table_end':ended=True;break
        if not table:
            if row[0].startswith('!'):md[row[0]].append(row[1:])
            continue
        if head is None:
            require(row[0]=='ID_REF' and len(row)==n+1 and len(set(row[1:]))==n and all(re.fullmatch(r'GSM\d+',x) for x in row[1:]),'series matrix header mismatch');head=row[1:];continue
        require(len(row)==n+1 and row[0] not in seen and row[0],'invalid probe/row width');seen.add(row[0]);genes.append(row[0]);
        try:v=[float(x) for x in row[1:]]
        except ValueError:v=[float('nan')]*n
        vals.append(v);require(len(vals)<=70000,'probe row limit')
    require(ended and head and len(vals)>=10000,'incomplete expression matrix')
    require(md.get('!Series_geo_accession')==[[accession]],'series identity mismatch')
    require(md.get('!Sample_geo_accession')==[head],'GSM metadata/matrix order mismatch')
    require(md.get('!Sample_platform_id')==[[platform]*n],'platform mismatch')
    titles=md.get('!Sample_title',[[]])[0];require(len(titles)==n,'sample title coverage mismatch')
    processing=' '.join(x for a in md.get('!Sample_data_processing',[]) for x in a).lower()
    require('mas5' in processing or 'mas 5' in processing,'normalization provenance missing')
    if paired:
        require(re.search(r'log\s*2|log2',processing),'reviewed log2 normalization not verified')
        pairs=defaultdict(dict)
        for i,title in enumerate(titles):
            tissue='M' if re.fullmatch(r'EA1690_\d+: brain metastases',title,re.I) else 'P' if re.fullmatch(r'EA1690_\d+: primary breast cancer',title,re.I) else None
            labels=[m.group(1) for r in md.get('!Sample_characteristics_ch1',[]) if len(r)==n and (m:=re.fullmatch(r'paired sample:\s*(\d+)',r[i],re.I))]
            require(tissue and len(labels)==1 and tissue not in pairs[labels[0]],'explicit patient pairing unavailable or ambiguous');pairs[labels[0]][tissue]=i
        require(len(pairs)==16 and all(set(v)=={'P','M'} for v in pairs.values()),'16 complete independent patient pairs not established')
        order=sorted(pairs);groups=([pairs[k]['P'] for k in order],[pairs[k]['M'] for k in order]);mat=np.asarray(vals,dtype=float)
    else:
        require(not re.search(r'log\s*2|log2',processing),'unexpected log transformation in MAS5 provenance')
        groups=([i for i,t in enumerate(titles) if t.startswith('breast_primary_')],[i for i,t in enumerate(titles) if t.startswith('brain_met_')]);require(tuple(map(len,groups))==(19,19),'reviewed unpaired groups not established');mat=np.asarray(vals,dtype=float);mat=np.where(mat>0,mat,np.nan);mat=np.log2(mat)
    return genes,mat,groups,paired

def parse_platform(raw):
    rd=csv.reader(io.StringIO(raw.decode('utf-8-sig',errors='replace')),delimiter='\t'); head=None; out={};dups=set()
    for row in rd:
        if not row or row[0].startswith(('!','#','^')):continue
        if head is None:
            head=row; normalized=[re.sub(r'[^a-z0-9]','',x.lower()) for x in head];require('id' in normalized and 'genesymbol' in normalized,'platform symbol column missing');p=normalized.index('id');s=normalized.index('genesymbol');continue
        if len(row)<=max(p,s):continue
        probe,symbol=row[p].strip(),row[s].strip();
        if probe in out:dups.add(probe)
        if probe and GENE.fullmatch(symbol):out[probe]=symbol
    for k in dups:out.pop(k,None)
    require(len(out)>=1000,'annotation coverage insufficient');return out

def collapse_and_test(probes,mat,groups,paired,mapping):
    by=defaultdict(list)
    for i,p in enumerate(probes):
        if p in mapping and np.isfinite(mat[i]).all():by[mapping[p]].append(i)
    require(len(by)>=1000,'too few mapped finite genes');symbols=sorted(by);x=np.asarray([np.median(mat[by[s]],axis=0) for s in symbols]);p,m=groups;xp=x[:,p];xm=x[:,m];delta=xm.mean(1)-xp.mean(1)
    if paired:
        d=xm-xp;sd=d.std(1,ddof=1);test=ttest_1samp(d,0,axis=1).pvalue;effect=np.divide(delta,sd,out=np.full_like(delta,np.nan),where=sd>0)
    else:
        sd=np.sqrt(((len(p)-1)*xp.var(1,ddof=1)+(len(m)-1)*xm.var(1,ddof=1))/(len(p)+len(m)-2));test=ttest_ind(xm,xp,axis=1,equal_var=False).pvalue;effect=np.divide(delta,sd,out=np.full_like(delta,np.nan),where=sd>0)*(1-3/(4*(len(p)+len(m))-9))
    ok=np.isfinite(test)&np.isfinite(effect)&np.isfinite(delta);require(int(ok.sum())>=1000,'too few tested genes');rows=[{'symbol':symbols[i],'mean_log2_difference':float(delta[i]),'standardized_effect':float(effect[i]),'p':float(test[i]),'probe_count':len(by[symbols[i]])} for i in np.flatnonzero(ok)]
    for r,q in zip(rows,bh([r['p'] for r in rows])):r['fdr']=q
    return rows,len(by)

def array_task(t,out):
    a=t['accession'];platform,n,paired=ARRAY[a];url=gsepath(a)+'matrix/'+a+'_series_matrix.txt.gz';raw=fetch(url,50*MB);probes,mat,groups,paired=parse_series_matrix(gzread(raw,250*MB,require),a)
    purl=f'https://ftp.ncbi.nlm.nih.gov/geo/platforms/{platform[:-3]}nnn/{platform}/annot/{platform}.annot.gz';araw=fetch(purl,32*MB);mapping=parse_platform(gzread(araw,160*MB,require));rows,mapped=collapse_and_test(probes,mat,groups,paired,mapping);write_rows(out/'gene_statistics.csv',rows)
    return {'accession':a,'matrix_url':url,'matrix_sha256':digest(raw),'platform_url':purl,'platform_sha256':digest(araw),'gene_statistics_sha256':digest((out/'gene_statistics.csv').read_bytes()),'samples':n,'groups':[len(g) for g in groups],'paired':paired,'probes':len(probes),'mapped_genes':mapped,'tested_genes':len(rows),'fdr_lt_05':sum(r['fdr']<.05 for r in rows),'method':'Median of unambiguous symbol-mapped probes; paired t-test (log2 MAS5)' if paired else 'Median of unambiguous symbol-mapped probes; Welch t-test on log2 positive MAS5, Hedges g','limitations':'Distinct paired FFPE cohort; treatment and subtype differences remain' if paired else 'HER2+ unpaired laser-capture epithelial cells; institution/year confounded with group; not a matched bulk replication'}

def panel_task(t,root):
    a=t['accession'];d=root/'cohorts'/('v4-result-'+a.lower()+'-array');r=json.loads((d/'result.json').read_text());require(r['status']=='completed' and r['id']==a.lower()+'-array','upstream array gate not passed');m=r['metrics'];raw=(d/'gene_statistics.csv').read_bytes();require(digest(raw)==m['gene_statistics_sha256'],'array result hash mismatch');by={x['symbol']:x for x in csv.DictReader(io.StringIO(raw.decode()))};require(len(by)==m['tested_genes'],'gene statistics mismatch');parent,sha=load_parent(root/'parent');mapping,ann=annotation(root/'annotations','hgnc');base={v:parent[k] for k,v in mapping.items() if k in parent};res=[]
    for gene in t['genes']:
        if gene not in by or gene not in base:continue
        x=by[gene];y=base[gene];d1=float(x['mean_log2_difference']);d2=y['mean_difference'];q=float(x['fdr']);require(all(math.isfinite(v) for v in [d1,d2,q]) and 0<=q<=1,'invalid external statistics');res.append({'symbol':gene,'parent_delta':d2,'parent_fdr':y['fdr'],'external_delta':d1,'external_fdr':q,'same_direction':d1*d2>0,'both_fdr_lt_05_same_direction':d1*d2>0 and q<.05 and y['fdr']<.05})
    require(len(res)>=max(3,math.ceil(.5*len(t['genes']))),'insufficient cross-platform panel coverage');return {'accession':a,'parent_sha256':sha,'external_sha256':m['gene_statistics_sha256'],'genes':res,'requested':len(t['genes']),'overlap':len(res),'same_direction':sum(x['same_direction'] for x in res),'both_fdr_lt_05_same_direction':sum(x['both_fdr_lt_05_same_direction'] for x in res),'limitations':m['limitations']+'; direction consistency only; no pooled effect, no claim of cohort independence without provenance review'}

def sparse_task(t,root):
    a=t['accession'];s=t['series'];raw=fetch(sample_url(a),2*MB);files=sample_files(raw,a,s,require,allow_empty=True)
    if not files:files=sample_files(fetch(sample_url(a,True),8*MB),a,s,require,allow_empty=True)
    if not files:files=sample_html_files(fetch(sample_url(a,True,True),4*MB),a,require)
    hashes={};parts={}
    if t['mode']=='spatial':
        choices=[f for f in files if f.endswith('_processed.tar.gz')];require(len(choices)==1,'unique spatial archive required');name=choices[0];arc=fetch(files[name],MAX_ARCHIVE);hashes[name]=digest(arc);parts=unpack_spatial(arc,require)
    else:
        for key,ending in [('barcodes.tsv.gz',('barcodes.tsv.gz',)),('features.tsv.gz',('features.tsv.gz','genes.tsv.gz')),('matrix.mtx.gz',('matrix.mtx.gz',))]:
            candidates=[n for n in files if n.endswith(ending)];require(len(candidates)==1,'unique matrix component required: '+key);name=candidates[0];b=fetch(files[name],MAX_ARCHIVE);hashes[name]=digest(b);parts[key]=b
    # First retain all V3 integrity checks, then resolve exact stable Ensembl IDs or symbols.
    metrics=qc_10x(parts,t['genes'],require);features=list(csv.reader(io.StringIO(gzread(parts['features.tsv.gz'],12*MB,require).decode()),delimiter='\t'));mat=mmread(io.BytesIO(gzread(parts['matrix.mtx.gz'],MAX_MATRIX,require))).tocsr();mapping,anno=annotation(root/'annotations','hgnc');rev={v:k for k,v in mapping.items()};totals=np.asarray(mat.sum(axis=0)).ravel();detected={};vectors={}
    for gene in t['genes']:
        gid=rev.get(gene);hit=[i for i,f in enumerate(features) if (len(f)<3 or f[2]=='Gene Expression') and (f[1]==gene or (gid and f[0].split('.')[0]==gid))]
        if len(hit)!=1:detected[gene]={'status':'not_in_annotation' if not hit else 'ambiguous_mapping'};continue
        row=mat.getrow(hit[0]).toarray().ravel();vectors[gene]=row;detected[gene]={'status':'measured','feature_id':features[hit[0]][0],'feature_symbol':features[hit[0]][1],'detected':int((row>0).sum()),'counts':int(row.sum()),'fraction':float((row>0).mean()),'counts_per_million_total':float(row.sum()*1e6/totals.sum())}
    anchor=t['anchor'];comparisons=[]
    if anchor in vectors:
        aa=vectors[anchor]>0
        for g,x in vectors.items():
            if g==anchor:continue
            bb=x>0;comparisons.append({'gene':g,'anchor':anchor,'both_detected':int((aa&bb).sum()),'anchor_detected':int(aa.sum()),'other_detected':int(bb.sum()),'fraction_both_given_anchor':float((aa&bb).sum()/aa.sum()) if aa.any() else None})
    metrics.update({'accession':a,'series':s,'files_sha256':hashes,'hgnc_sha256':anno['derived_sha256'],'resolved_candidates':detected,'co_detection_descriptive':comparisons,'limitations':'Each library is a technical/biological specimen, not independent cells as patient replicates. Co-detection is not colocalization, causality, or association testing. Missing features are not zero expression.'});return metrics

def geo_task(t):
    a=t['accession'];raw=fetch(geo_url(a),16*MB);m=parse_soft(raw,a);return {'accession':a,'source_sha256':digest(raw),'sample_count':m['sample_count'],'supplementary_files':m['supplementary_files'],'pubmed_ids':m['pubmed_ids'],'limitations':'Registered samples are not necessarily independent donors; public data inventory only.'}

def crc_annotation(t):
    a='GSE132465';m=parse_soft(fetch(geo_url(a),8*MB),a);name=a+'_GEO_processed_CRC_10X_cell_annotation.txt.gz';require(name in m['supplementary_files'],'annotation file not listed');url=gsepath(a)+'suppl/'+name;raw=fetch(url,8*MB);txt=gzread(raw,32*MB,require).decode('utf-8-sig');rd=csv.reader(io.StringIO(txt),delimiter='\t');head=next(rd);counts=Counter();width=Counter();seen=set();dup=0
    for row in rd:
        if not row:continue
        width[len(row)]+=1;require(len(row)==len(head) or len(row)==len(head)+1,'annotation width mismatch');counts['rows']+=1
        if row[0] in seen:dup+=1
        seen.add(row[0]);require(counts['rows']<=100000,'annotation row limit')
    require(counts['rows']>=60000,'annotation rows unexpectedly few');return {'source':url,'sha256':digest(raw),'annotation_rows':counts['rows'],'header_fields':len(head),'row_width_distribution':dict(width),'first_field_duplicates':dup,'expected_cells':63689,'registered_samples':m['sample_count'],'limitations':'Schema and row audit only; first field is not assumed to be cell ID or donor. No raw patient reads accessed.'}

def format_profile(raw):
    lines=raw.decode('utf-8-sig',errors='strict').splitlines();require(lines,'empty count file');head=lines[0];sep='\t' if '\t' in head else ',' if ',' in head else None;require(sep,'unreviewed delimiter');rows=list(csv.reader(lines,delimiter=sep));w=Counter(map(len,rows[1:]));first=Counter();numeric=0;negative=0;noninteger=0
    for row in rows[1:]:
        if not row:continue
        first[row[0]]+=1
        for v in row[1:]:
            try:f=float(v);numeric+=int(math.isfinite(f));negative+=int(f<0);noninteger+=int(math.isfinite(f) and f!=int(f))
            except (ValueError,OverflowError):pass
    return {'delimiter':'tab' if sep=='\t' else 'comma','header_width':len(rows[0]),'data_rows':len(rows)-1,'row_widths':dict(w),'duplicate_first_fields':sum(x-1 for x in first.values() if x>1),'numeric_fields':numeric,'negative_fields':negative,'noninteger_fields':noninteger,'blank_header_fields':sum(not x.strip() for x in rows[0]),'duplicate_header_fields':len(rows[0])-len(set(rows[0]))}

def format_task(t):
    a=t['accession'];m=parse_soft(fetch(geo_url(a),8*MB),a);name=a+'_raw_counts_All_samples.txt.gz' if a=='GSE288479' else a+'_RAW.tar';require(name in m['supplementary_files'],'reviewed count source missing');url=gsepath(a)+'suppl/'+name;raw=fetch(url,48*MB);profiles=[]
    if a=='GSE288479':profiles=[format_profile(gzread(raw,96*MB,require))]
    else:
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as z:
            for member in z:
                if not member.isfile() or not member.name.endswith('.txt.gz'):continue
                require(member.size<=12*MB and len(profiles)<6,'count archive member budget');b=z.extractfile(member).read(member.size+1);profiles.append(format_profile(gzread(b,20*MB,require)))
        require(len(profiles)==6,'six count files not established')
    return {'accession':a,'source':url,'sha256':digest(raw),'profiles':profiles,'limitations':'Aggregate format diagnosis only. Duplicate IDs, malformed headers and non-integer values are not silently repaired; group labels and transformations need manual review.'}

def tmt_header():
    from openpyxl import load_workbook
    raw=bounded(TMT_URL,96*MB)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:require(sum(x.file_size for x in z.infolist())<=512*MB and z.testzip() is None,'workbook integrity budget')
    b=load_workbook(io.BytesIO(raw),read_only=True,data_only=True);results=[]
    try:
        for ws in b.worksheets:
            if not re.search(r'(?:table\s*)?S[23]\b',ws.title,re.I):continue
            ws.reset_dimensions();rows=0;width=Counter();numeric_cols=Counter();missing_cols=Counter();header_types=[]
            for row in ws.iter_rows(values_only=True):
                if not any(v is not None for v in row):continue
                rows+=1;require(rows<=20000 and len(row)<=100,'workbook limits');width[len(row)]+=1
                if rows<=8:header_types.append({'row':rows,'nonempty':sum(v is not None for v in row),'text':sum(isinstance(v,str) for v in row),'numeric':sum(isinstance(v,(int,float)) and not isinstance(v,bool) for v in row),'label_terms':sorted(set(w for v in row if isinstance(v,str) for w in re.findall(r'\b(?:protein|gene|peptide|phospho|site|sample|patient|treatment|response|AURKB)\b',v,re.I)))})
                else:
                    for i,v in enumerate(row):
                        if v is None:missing_cols[i]+=1
                        elif isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v):numeric_cols[i]+=1
            results.append({'sheet':ws.title,'rows':rows,'widths':dict(width),'first_eight_row_types':header_types,'numeric_column_count':len(numeric_cols),'numeric_cells_by_column':dict(numeric_cols),'empty_cells_by_column':dict(missing_cols)})
    finally:b.close()
    require(len(results)==2,'reviewed workbook sheets missing');return {'source':TMT_URL,'sha256':digest(raw),'sheets':results,'limitations':'Header and missingness audit; no sample-level abundance, patient labels, or AURKB kinase activity inference.'}

KINDS={'array':'external_processed_array_analysis','panel':'cross_cohort_direction_exploratory','sparse':'processed_sparse_matrix_descriptive','geo':'public_metadata','crc_annotation':'public_annotation_structure','format':'processed_count_format_audit','tmt_header':'processed_proteomics_structure','paper':'public_data_availability'}
def run(t,root,out):
    out.mkdir(parents=True,exist_ok=True);k=t['kind'];r={'id':t['id'],'kind':k,'task_sha256':task_hash(t),'status':'blocked','evidence_tier':'none','metrics':{}}
    try:
        m=(array_task(t,out) if k=='array' else panel_task(t,root) if k=='panel' else sparse_task(t,root) if k=='sparse' else geo_task(t) if k=='geo' else crc_annotation(t) if k=='crc_annotation' else format_task(t) if k=='format' else tmt_header() if k=='tmt_header' else paper_data(t['pmcid']));r.update(status='completed',evidence_tier=KINDS[k],metrics=m)
        if k=='panel':write_rows(out/'panel.csv',m['genes'])
    except (Blocked,ValueError,OSError,KeyError,RuntimeError,IndexError,tarfile.TarError,zipfile.BadZipFile) as e:r['reason']=type(e).__name__+': '+str(e)[:300]
    except Exception as e:r.update(status='failed',reason=type(e).__name__+': '+str(e)[:300])
    (out/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({k:r.get(k) for k in ['id','status','evidence_tier','reason']}));return r

def collect(tasks,root,out):
    out.mkdir(parents=True,exist_ok=True);by=defaultdict(list)
    for p in root.rglob('result.json'):
        try:r=json.loads(p.read_text());by[r['id']].append(r)
        except (ValueError,KeyError):continue
    results=[]
    for t in tasks:
        c=by[t['id']];valid=len(c)==1 and c[0].get('task_sha256')==task_hash(t) and c[0].get('kind')==t['kind'] and c[0].get('status') in {'completed','blocked','failed'};results.append(c[0] if valid else {'id':t['id'],'kind':t['kind'],'status':'missing_or_invalid','evidence_tier':'none','reason':'Missing, duplicate, stale or incompatible artifact'})
    counts=Counter(r['status'] for r in results);summary={'registered':len(tasks),'valid_results':len(tasks)-counts['missing_or_invalid'],'status_counts':dict(counts),'evidence_tiers':dict(Counter(r['evidence_tier'] for r in results)),'review_ids':[r['id'] for r in results if r['status']!='completed'],'results':results};(out/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n');(out/'summary.md').write_text('# V4 public research batch\n\n'+str(dict(counts))+'\n\n| Task | Status | Evidence tier |\n|---|---|---|\n'+'\n'.join(f"| {r['id']} | {r['status']} | {r['evidence_tier']} |" for r in results)+'\n\nCompleted means adapter execution, not causal, clinical, spatial or independent cohort validation.\n');print(json.dumps({k:v for k,v in summary.items() if k!='results'}));return counts

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);q=s.add_parser('plan');q.add_argument('--group',choices=['array','panel','other'],required=True);q=s.add_parser('run');q.add_argument('--id',required=True);q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);q=s.add_parser('collect');q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);a=p.parse_args();tasks=registry()
    if a.cmd=='plan':print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in tasks if (t['kind']==a.group if a.group!='other' else t['kind'] not in {'array','panel'})]},separators=(',',':')));return 0
    if a.cmd=='run':return int(run(next(t for t in tasks if t['id']==a.id),a.input,a.out)['status']=='failed')
    c=collect(tasks,a.input,a.out);return int(c['failed']>0 or c['missing_or_invalid']>0)
if __name__=='__main__':sys.exit(main())
