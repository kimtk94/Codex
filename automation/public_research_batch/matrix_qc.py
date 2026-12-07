"""Public 10x matrix structural QC and aggregate detection, never patient inference."""
import csv
import gzip
import hashlib
import io
import re
import tarfile
from pathlib import PurePosixPath
from urllib.parse import urlencode, urlparse, urlunparse, parse_qs, unquote
from html.parser import HTMLParser

MB=1024*1024
MAX_ARCHIVE=100*MB
MAX_EXPANDED=512*MB
MAX_MATRIX=512*MB
MAX_NNZ=40_000_000


def gzread(data,limit,require):
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        raw=f.read(limit+1)
    require(0<len(raw)<=limit,'gzip expansion/empty limit')
    return raw


def sample_files(raw, accession, series, require, allow_empty=False):
    rows={}
    for line in raw.decode('utf-8','replace').splitlines():
        if line.startswith('!Sample_') and ' = ' in line:
            k,v=line.split(' = ',1); rows.setdefault(k,[]).append(v.strip())
    require(rows.get('!Sample_geo_accession')==[accession] and series in rows.get('!Sample_series_id',[]),'sample identity/series membership mismatch')
    files={}
    for link in [v for k,values in rows.items() if re.fullmatch(r'!Sample_supplementary_file(?:_\d+)?',k) for v in values]:
        p=urlparse(link); name=PurePosixPath(p.path).name
        if p.hostname!='ftp.ncbi.nlm.nih.gov' or p.scheme not in {'ftp','https'}: continue
        require(p.port in (None,443) and not p.username and not p.password and re.fullmatch(r'[A-Za-z0-9_.-]+',name),'unexpected sample file URL')
        require(f'/{accession}/suppl/' in p.path and name.startswith(accession+'_'),'sample supplementary path mismatch')
        require(name not in files,'duplicate supplementary filename')
        files[name]=urlunparse(('https',p.netloc,p.path,'','',''))
    require(files or allow_empty,'no reviewed public supplementary URLs')
    return files


class GeoLinks(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            href=dict(attrs).get('href')
            if href: self.links.append(href)


def sample_html_files(raw,accession,require):
    # Only accept links from the public GEO record, not a guessed filename.
    parser=GeoLinks(); parser.feed(raw.decode('utf-8','replace')); files={}
    prefix=f'/geo/samples/{accession[:-3]}nnn/{accession}/suppl/'
    for href in parser.links:
        p=urlparse(href); name=None
        if p.hostname=='ftp.ncbi.nlm.nih.gov' and p.scheme in ('ftp','https') and p.path.startswith(prefix) and not p.username and not p.password and p.port in (None,443):
            name=unquote(p.path[len(prefix):])
        elif p.hostname in (None,'www.ncbi.nlm.nih.gov','ncbi.nlm.nih.gov') and p.scheme in ('','https') and p.path.rstrip('/')=='/geo/download':
            q=parse_qs(p.query)
            if q.get('acc')==[accession] and len(q.get('file',[]))==1: name=q['file'][0]
        if name and name.startswith(accession+'_') and re.fullmatch(r'[A-Za-z0-9_.-]+',name):
            files[name]='https://ftp.ncbi.nlm.nih.gov'+prefix+name
    require(files,'no public sample supplementary links in full GEO record'); return files


def unpack_spatial(raw, require):
    """Do not extract paths; choose unique filtered 10x matrix file group."""
    targets={'barcodes.tsv.gz','features.tsv.gz','matrix.mtx.gz'}; groups={}; total=0
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r|gz') as tar:
        for member in tar:
            require(member.size>=0,'invalid member length'); total+=member.size
            require(total<=MAX_EXPANDED,'tar expansion budget exceeded')
            p=PurePosixPath(member.name)
            require(not p.is_absolute() and '..' not in p.parts and not member.issym() and not member.islnk(),'unsafe tar member')
            if not member.isfile() or p.name not in targets: continue
            require(member.size<=MAX_ARCHIVE,'matrix member budget exceeded')
            group=groups.setdefault(str(p.parent),{}); require(p.name not in group,'duplicate matrix member')
            group[p.name]=tar.extractfile(member).read(member.size+1)
            require(len(group[p.name])==member.size,'truncated matrix member')
    complete=[(k,v) for k,v in groups.items() if set(v)==targets]
    preferred=[x for x in complete if 'filtered_feature_bc_matrix' in PurePosixPath(x[0]).parts]
    selected=preferred or complete
    require(len(selected)==1,'unique filtered matrix group not established')
    return selected[0][1]


def qc_10x(files, genes, require):
    import numpy as np
    from scipy.io import mmread
    features=list(csv.reader(io.StringIO(gzread(files['features.tsv.gz'],12*MB,require).decode()),delimiter='\t'))
    barcodes=gzread(files['barcodes.tsv.gz'],12*MB,require).decode().splitlines()
    require(features and all(len(f)>=2 and f[0] and f[1] for f in features),'invalid feature rows')
    require(len({f[0] for f in features})==len(features),'duplicate feature IDs')
    require(barcodes and len(set(barcodes))==len(barcodes) and all(barcodes),'duplicate/empty barcodes')
    raw=gzread(files['matrix.mtx.gz'],MAX_MATRIX,require)
    stream=io.BytesIO(raw); header=stream.readline().decode('ascii').strip().lower()
    require(header=='%%matrixmarket matrix coordinate integer general','unsupported Matrix Market count type')
    line=stream.readline()
    while line.startswith(b'%'): line=stream.readline()
    shape=tuple(map(int,line.split())); require(len(shape)==3 and shape[:2]==(len(features),len(barcodes)) and 0<shape[2]<=MAX_NNZ,'matrix dimensions/nnz budget mismatch')
    matrix=mmread(io.BytesIO(raw)).tocoo()
    require(matrix.shape==shape[:2] and matrix.nnz==shape[2] and np.issubdtype(matrix.data.dtype,np.integer) and bool(np.all((matrix.data>0)&(matrix.data<=1_000_000_000))),'count matrix values or nnz invalid')
    # Duplicate coordinates would otherwise inflate candidate detection.
    csr=matrix.tocsr(); require(csr.nnz==matrix.nnz,'duplicate count coordinates')
    totals=np.asarray(csr.sum(axis=0)).ravel(); detected=np.asarray(csr.getnnz(axis=0)).ravel()
    metrics={'features':len(features),'barcodes':len(barcodes),'nonzero_entries':int(csr.nnz),'total_counts':int(totals.sum()),'median_counts_per_barcode':float(np.median(totals)),'median_detected_features_per_barcode':float(np.median(detected)),'zero_count_barcodes':int(np.sum(totals==0)),'candidates':{}}
    for g in genes:
        hits=[i for i,f in enumerate(features) if f[1]==g and (len(f)<3 or f[2]=='Gene Expression')]
        if len(hits)!=1:
            metrics['candidates'][g]={'status':'missing' if not hits else 'ambiguous_symbol'}; continue
        row=csr.getrow(hits[0]); metrics['candidates'][g]={'status':'observed' if row.nnz else 'not_detected','feature_id':features[hits[0]][0],'detected_barcodes':int(row.nnz),'total_counts':int(row.sum()),'detection_fraction':float(row.nnz/len(barcodes))}
    return metrics


def run_sample_qc(task,result,mark,fetch,require):
    a=task['accession']; mark(1,'not_run','fetch GEO sample metadata')
    u='https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?'+urlencode({'acc':a,'targ':'self','form':'text','view':'brief'})
    files=sample_files(fetch(u,2*MB),a,task['series'],require,allow_empty=True); mark(1,'passed','GSM identity and series membership confirmed')
    mark(2,'not_run','retrieve live sample supplementary links')
    listing='SOFT brief'
    if not files:
        full=u.replace('view=brief','view=full'); files=sample_files(fetch(full,8*MB),a,task['series'],require,allow_empty=True); listing='SOFT full'
    if not files:
        html=u.replace('form=text','form=html').replace('view=brief','view=full'); files=sample_html_files(fetch(html,4*MB),a,require); listing='GEO HTML'
    mark(2,'passed','public processed files listed via '+listing)
    result['metrics']={'accession':a,'series':task['series'],'mode':task['mode'],'files':sorted(files),'listing_source':listing}; result['evidence_tier']='public_metadata'
    mark(3,'not_run','download bounded processed 10x files')
    hashes={}
    if task['mode']=='spatial':
        archives=[n for n in files if n.endswith('_processed.tar.gz')]; require(len(archives)==1,'unique processed spatial TAR not listed')
        raw=fetch(files[archives[0]],MAX_ARCHIVE); hashes[archives[0]]=hashlib.sha256(raw).hexdigest(); mark(3,'passed','processed spatial archive retrieved'); mark(4,'not_run','validate archive'); parts=unpack_spatial(raw,require)
    else:
        parts={}
        for key in ['barcodes.tsv.gz','features.tsv.gz','matrix.mtx.gz']:
            selected=[n for n in files if n==a+'_'+key]; require(len(selected)==1,'expected direct 10x file missing')
            data=fetch(files[selected[0]],MAX_ARCHIVE); hashes[selected[0]]=hashlib.sha256(data).hexdigest(); parts[key]=data
        mark(3,'passed','three processed 10x files retrieved')
    result['metrics']['sha256']=hashes; mark(6,'not_run','validate matrix and compute aggregate detection'); result['metrics'].update(qc_10x(parts,task['genes'],require)); mark(4,'passed','local SHA256 and gzip integrity; not publisher checksum'); mark(5,'passed','feature and barcode dimensions consistent; donor grouping not established'); mark(6,'passed','integer sparse matrix structural QC'); missing=[g for g,v in result['metrics']['candidates'].items() if v['status'] in {'missing','ambiguous_symbol'}]; mark(7,'blocked' if missing else 'passed','aggregate candidate detection; unresolved feature symbols: '+','.join(missing) if missing else 'aggregate candidate detection, not cell state or effect'); result['evidence_tier']='processed_matrix_qc'
    for i in (8,9,10,11,12): mark(i,'not_run','no differential, pathway, replication or patient-level inference; review labels and QC')
