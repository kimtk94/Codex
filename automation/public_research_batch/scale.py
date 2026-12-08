"""V7: pinned public matrices, depth-stratified marker co-detection, donor-level composition, and data discovery.
No per-barcode or patient-level exports. Metadata discovery never establishes use permission.
"""
import argparse,csv,io,json,math,re,sys,time
from collections import Counter,defaultdict
from pathlib import Path
from urllib.parse import urlencode,urlparse
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError,URLError
import numpy as np
from scipy.io import mmread
from engine import fetch,require,Blocked,geo_url,parse_soft
from advance import task_hash,gsepath,sample_url
from matrix_qc import sample_files,sample_html_files,unpack_spatial,gzread,MAX_ARCHIVE,MAX_MATRIX,MAX_NNZ
from followup import digest
from extension import collect
from next_batch import SALT_TASKS
ROOT=Path(__file__).resolve().parent
MB=1024*1024
GROUPS={'salt-intestine','salt-pbmc','pdac','hs'}
NETWORK={'crc','geo','discover','paper','rights'}

def write_rows(path,rows):
    require(rows,"empty output")
    keys=list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(rows)

def registry():
    obj=json.loads((ROOT/'scale_registry.json').read_text());ts=obj['tasks'];require(obj['schema_version']==1 and 0<len(ts)<=64,'registry size');ids={t['id'] for t in ts};require(len(ids)==len(ts) and all(re.fullmatch(r'[a-z0-9-]{1,64}',x) for x in ids),'task IDs');idx={t['id']:t for t in ts}
    for t in ts:
        k=t['kind'];require(k in NETWORK|{'reuse','matrix','group'},'invalid task kind')
        if k=='matrix':
            require(t['group'] in GROUPS and re.fullmatch(r'GSM\d+',t['accession']) and t['series'] in {'GSE293074','GSE235315','GSE295706'} and t['mode'] in {'spatial','single_cell'},'unreviewed matrix');require(0<len(t['pairs'])<=20 and len({tuple(x) for x in t['pairs']})==len(t['pairs']) and all(len(x)==2 and x[0]!=x[1] and all(re.fullmatch(r'[A-Za-z0-9-]+',g) for g in x) for x in t['pairs']),'invalid pairs');require(1<=len(t['file_hashes'])<=3 and all(re.fullmatch('[0-9a-f]{64}',h) for h in t['file_hashes'].values()),'missing file hashes')
        elif k=='group':require(t['group'] in GROUPS and set(t['dependencies'])=={s['id'] for s in ts if s['kind']=='matrix' and s['group']==t['group']},'group dependency mismatch')
        elif k=='reuse':require(t['group'] in GROUPS and len(t['sources'])>0 and all(x['version'] in {4,6} and re.fullmatch(r'[a-z0-9-]+',x['id']) and re.fullmatch(r'[a-f0-9]{64}',x['sha256']) for x in t['sources']),'prior reference invalid')
        elif k=='rights':require(re.fullmatch(r'PXD\d{6}',t['accession']),'invalid PXD')
        elif k=='paper':require(re.fullmatch(r'PMC\d+|10\.\d{4,9}/[^\s]+',t['identifier']),'invalid paper ID')
        elif k in {'crc','geo'}:require(t['accession'] in {'GSE132465','GSE144735'},'unreviewed series')
        elif k=='discover':require(10<len(t['query'])<=300 and all(ord(c)<128 for c in t['query']),'query bounds')
    return ts

def load_matrix(parts):
    features=list(csv.reader(io.StringIO(gzread(parts['features.tsv.gz'],12*MB,require).decode()),delimiter='\t'));barcodes=gzread(parts['barcodes.tsv.gz'],12*MB,require).decode().splitlines()
    require(features and all(len(f)>=2 and f[0] and f[1] for f in features) and len({f[0] for f in features})==len(features),'feature identity');require(barcodes and len(set(barcodes))==len(barcodes) and all(barcodes),'barcode identity')
    raw=gzread(parts['matrix.mtx.gz'],MAX_MATRIX,require);stream=io.BytesIO(raw);require(stream.readline().decode('ascii').strip().lower()=='%%matrixmarket matrix coordinate integer general','count type');line=stream.readline()
    while line.startswith(b'%'):line=stream.readline()
    shape=tuple(map(int,line.split()));require(len(shape)==3 and shape[:2]==(len(features),len(barcodes)) and 0<shape[2]<=MAX_NNZ,'matrix shape budget');m=mmread(io.BytesIO(raw)).tocoo();require(m.shape==shape[:2] and m.nnz==shape[2] and np.issubdtype(m.data.dtype,np.integer) and bool(np.all((m.data>0)&(m.data<=1_000_000_000))),'invalid counts');a=m.tocsr();require(a.nnz==m.nnz,'duplicate coordinates');return features,a

def pair_depth(a,b,totals):
    require(a.shape==b.shape==totals.shape and np.all(totals>=0),'vector dimensions');keep=totals>0;a=a[keep]>0;b=b[keep]>0;d=totals[keep];require(len(d)>0,'empty library');edges=np.unique(np.quantile(d,[.25,.5,.75]));bins=np.searchsorted(edges,d,side='right');observed=int((a&b).sum());expected=0.;strata=[]
    for i in sorted(set(bins.tolist())):
        k=bins==i;n=int(k.sum());na=int(a[k].sum());nb=int(b[k].sum());both=int((a[k]&b[k]).sum());expected+=na*nb/n;strata.append({'barcodes':n,'a':na,'b':nb,'both':both})
    aa=int(a.sum());bb=int(b.sum());unadjusted=aa*bb/len(d);adequate=aa>=20 and bb>=20 and expected>=1
    return {'eligible_barcodes':len(d),'a_detected':aa,'b_detected':bb,'both_detected':observed,'expected_unstratified':float(unadjusted),'expected_depth_stratified':float(expected),'depth_ratio':float(observed/expected) if adequate else None,'conditional_b_given_a':float(observed/aa) if aa else None,'b_prevalence':float(bb/len(d)),'depth_strata':strata,'status':'descriptive' if adequate else 'sparse_signal'}

def get_parts(t):
    a=t['accession'];raw=fetch(sample_url(a),2*MB)
    if t['group'].startswith('salt-'):
        require(a in SALT_TASKS and SALT_TASKS[a][1]==t['diet'] and '!Sample_title = '+SALT_TASKS[a][2] in raw.decode('utf-8','replace').splitlines(),'diet label mismatch')
    fs=sample_files(raw,a,t['series'],require,allow_empty=True)
    if not fs:fs=sample_files(fetch(sample_url(a,True),8*MB),a,t['series'],require,allow_empty=True)
    if not fs:fs=sample_html_files(fetch(sample_url(a,True,True),4*MB),a,require)
    prior=t['file_hashes'];require(set(prior)<=set(fs),'reviewed public matrix links absent');data={}
    for n,h in prior.items():
        b=fetch(fs[n],MAX_ARCHIVE);require(digest(b)==h,'matrix file hash changed; review required');data[n]=b
    if t['mode']=='spatial':require(len(data)==1,'archive ambiguity');return unpack_spatial(next(iter(data.values())),require)
    parts={}
    for key,ending in [('barcodes.tsv.gz',('barcodes.tsv.gz',)),('features.tsv.gz',('features.tsv.gz','genes.tsv.gz')),('matrix.mtx.gz',('matrix.mtx.gz',))]:
        names=[n for n in data if n.endswith(ending)];require(len(names)==1,'component ambiguity');parts[key]=data[names[0]]
    return parts

def matrix_task(t,out):
    features,m=load_matrix(get_parts(t));totals=np.asarray(m.sum(axis=0)).ravel();require(m.shape[1]==t['prior_barcodes'] and int(totals.sum())==t['prior_total'],'prior matrix dimension/count mismatch');genes=sorted({g for pair in t['pairs'] for g in pair});vec={};mapping={}
    for g in genes:
        fid=t['feature_ids'].get(g);hits=[i for i,f in enumerate(features) if (len(f)<3 or f[2]=='Gene Expression') and (f[0]==fid if fid else f[1]==g)]
        if len(hits)!=1:mapping[g]={'status':'missing' if not hits else 'ambiguous'};continue
        i=hits[0];vec[g]=m.getrow(i).toarray().ravel();mapping[g]={'status':'measured','feature_id':features[i][0]}
    rows=[]
    for a,b in t['pairs']:
        row={'a':a,'b':b}
        if a not in vec or b not in vec:row['status']='unresolved_feature'
        else:row.update(pair_depth(vec[a],vec[b],totals))
        rows.append(row)
    require(any(r['status'] in {'descriptive','sparse_signal'} for r in rows),'no resolved marker pairs');write_rows(out/'depth_codetection.csv',[{k:v for k,v in r.items() if k!='depth_strata'} for r in rows]);return {'accession':t['accession'],'group':t['group'],'diet':t['diet'],'barcodes':m.shape[1],'total_counts':int(totals.sum()),'source_hashes':t['file_hashes'],'feature_mapping':mapping,'pairs':rows,'note':'Depth-stratified expected counts are descriptive conditional-independence baselines. Not a hypothesis test, cell-type assignment, spatial proximity, or independent cell replication.'},'partial' if any(r['status']!='descriptive' for r in rows) else 'completed'

def stats(v):
    return {'n':len(v),'median':float(np.median(v)) if v else None,'min':min(v) if v else None,'max':max(v) if v else None}

def group_task(t,root,out):
    specs={s['id']:s for s in registry()};rows=[];missing=[];data=[]
    for id in t['dependencies']:
        path=root/'matrix'/('v7-result-'+id)/'result.json'
        if not path.exists():missing.append(id);continue
        r=json.loads(path.read_text());s=specs[id];m=r.get('metrics',{})
        if r.get('task_sha256')!=task_hash(s) or r.get('status') not in {'completed','partial'} or m.get('accession')!=s['accession'] or m.get('group')!=t['group'] or m.get('source_hashes')!=s['file_hashes']:missing.append(id);continue
        data.append(m)
    require(data,'no verified upstream matrix results');diets=['HS','NS'] if t['group'].startswith('salt-') else [None];pairs=specs[t['dependencies'][0]]['pairs']
    for a,b in pairs:
        for diet in diets:
            members=[m for m in data if m['diet']==diet];vs=[x['depth_ratio'] for m in members for x in m['pairs'] if x['a']==a and x['b']==b and x['status']=='descriptive' and x['depth_ratio'] is not None];rows.append({'a':a,'b':b,'diet':diet,'verified_libraries':len(members),**stats(vs)})
    write_rows(out/'library_depth_summary.csv',rows);return {'group':t['group'],'expected_libraries':len(t['dependencies']),'verified_libraries':len(data),'missing_libraries':missing,'pairs':rows,'note':'Unweighted library-level summaries. No confirmed independent animal/person replicates; no p-values, no spatial or cell-type claims.'},'partial' if missing or any(x['n']!=x['verified_libraries'] for x in rows) else 'completed'

def load_prior(ref,root):
    v=ref['version'];p=root/f'v{v}'/'collected'/f'v{v}-result-{ref["id"]}'/'result.json';require(p.is_file(),'prior artifact missing');raw=p.read_bytes();require(digest(raw)==ref['sha256'],'prior result SHA mismatch');r=json.loads(raw);require(r['id']==ref['id'] and r['status'] in {'completed','partial'},'prior identity/status');return r['metrics']

def reuse_task(t,root,out):
    data=[load_prior(ref,root) for ref in t['sources']];rows=[]
    if t['group'].startswith('salt-'):
        for g in sorted({g for m in data for g in m['candidates']}):
            vals={d:[m['candidates'][g]['detection_fraction'] for m in data if m['diet']==d and m['candidates'].get(g,{}).get('status') in {'observed','not_detected'}] for d in ['HS','NS']}
            if min(map(len,vals.values()))<3:rows.append({'gene':g,'hs_n':len(vals['HS']),'ns_n':len(vals['NS']),'status':'insufficient'});continue
            a,b=vals['HS'],vals['NS'];diff=float(np.median(a)-np.median(b));loo=[float(np.median(a[:i]+a[i+1:])-np.median(b[:j]+b[j+1:])) for i in range(len(a)) for j in range(len(b))];rows.append({'gene':g,'hs_n':len(a),'ns_n':len(b),'median_difference':diff,'leave_one_each_min':min(loo),'leave_one_each_max':max(loo),'all_leave_one_same_nonzero_sign':bool(diff!=0 and all(x*diff>0 for x in loo)),'status':'descriptive'})
        note='Leave-one-library-per-group sensitivity of detection-fraction medians. Animal independence and tissue composition remain unverified.'
    else:
        for m in data:
            n=m['barcodes'];require(n>0,'invalid barcodes')
            for r in m['co_detection_descriptive']:
                a,b,c=r['anchor_detected'],r['other_detected'],r['both_detected'];require(0<=c<=min(a,b)<=n and max(a,b)<=n and c>=max(0,a+b-n),'invalid joint counts');exp=a*b/n;rows.append({'accession':m['accession'],'anchor':r['anchor'],'gene':r['gene'],'barcodes':n,'both_detected':c,'expected_independence':exp,'ratio_unadjusted':c/exp if min(a,b)>=20 and exp>=1 else None,'conditional_minus_prevalence':c/a-b/n if a else None})
        note='Baseline unadjusted joint detection from prior aggregate counts, for comparison to V7 depth strata. No cell-level inference.'
    require(rows,'no prior aggregate contrasts');write_rows(out/'robustness.csv',rows);return {'group':t['group'],'libraries':len(data),'rows':rows,'note':note},'completed'

def crc_parse(raw,titles):
    require(len(titles)==33 and all(re.fullmatch(r'SMC\d{2}-[TN]',x) for x in titles) and sum(x.endswith('-N') for x in titles)==10,'CRC title design');rd=csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t');head=next(rd);require(head==['Index','Patient','Class','Sample','Cell_type','Cell_subtype'],'reviewed CRC schema mismatch');rows=[r for r in rd if r];require(len(rows)==63689 and all(len(r)==6 and all(r) for r in rows),'annotation shape');require(len({r[0] for r in rows})==len(rows) and {r[3] for r in rows}==titles,'annotation identity');types=sorted({r[4] for r in rows});require(len(types)==6 and len({r[5] for r in rows})==36 and len({r[1] for r in rows})==23 and len({r[2] for r in rows})==2,'reviewed cardinality');patient_by={s:{r[1] for r in rows if r[3]==s} for s in titles};require(all(len(x)==1 for x in patient_by.values()),'ambiguous sample patient');by_patient=defaultdict(list);classes=defaultdict(set)
    for r in rows:classes[r[3]].add(r[2])
    for s,ps in patient_by.items():by_patient[next(iter(ps))].append(s)
    require(len(by_patient)==23 and all(len(x)<=2 and len({s[-1] for s in x})==len(x) for x in by_patient.values()),'patient mapping');require(all(len(x)==1 for x in classes.values()) and len({next(iter(classes[s])) for s in titles if s.endswith('-T')})==1 and len({next(iter(classes[s])) for s in titles if s.endswith('-N')})==1 and {next(iter(classes[s])) for s in titles if s.endswith('-T')}!={next(iter(classes[s])) for s in titles if s.endswith('-N')},'class/sample disagreement');pairs=[{s[-1]:s for s in x} for x in by_patient.values() if len(x)==2];require(len(pairs)==10 and all(set(x)=={'T','N'} and x['T'][:-2]==x['N'][:-2] for x in pairs),'patient pair mismatch');n=Counter(r[3] for r in rows);c=Counter((r[3],r[4]) for r in rows);results=[]
    for g in types:
        diff=[c[p['T'],g]/n[p['T']]-c[p['N'],g]/n[p['N']] for p in pairs];loo=[float(np.median(diff[:i]+diff[i+1:])) for i in range(len(diff))];results.append({'cell_type':g,'paired_patients':10,'median_fraction_difference':float(np.median(diff)),'mean_fraction_difference':float(np.mean(diff)),'positive_pairs':sum(x>0 for x in diff),'negative_pairs':sum(x<0 for x in diff),'leave_one_min':min(loo),'leave_one_max':max(loo)})
    return results

def crc_task(t,out):
    a=t['accession'];m=parse_soft(fetch(geo_url(a,True),16*MB),a);name=a+'_GEO_processed_CRC_10X_cell_annotation.txt.gz';require(name in m['supplementary_files'],'annotation source not listed');raw=fetch(gsepath(a)+'suppl/'+name,8*MB);require(digest(raw)==t['sha256'],'reviewed annotation changed');rows=crc_parse(gzread(raw,32*MB,require),set(m['titles'].values()));write_rows(out/'paired_celltype_summary.csv',rows);return {'accession':a,'cells':63689,'patients':23,'matched_patients':10,'broad_types':6,'summary':rows,'annotation_sha256':digest(raw),'note':'Author-provided processed labels; paired patient-level descriptive fractions. Dissociation/sampling bias; no spatial, BMI or causal inference.'}

def discovery(t):
    query='('+t['query']+') AND gse[Entry Type]';base='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/';url=base+'esearch.fcgi?'+urlencode({'db':'gds','term':query,'retmode':'json','retmax':12});raw=fetch(url);s=json.loads(raw)['esearchresult'];ids=s.get('idlist',[]);require(len(ids)<=12 and all(re.fullmatch(r'\d+',x) for x in ids),'GEO search IDs');hits=[]
    if ids:
        result=json.loads(fetch(base+'esummary.fcgi?'+urlencode({'db':'gds','id':','.join(ids),'retmode':'json'}),4*MB))['result']
        for i in ids:
            v=result.get(i,{});a=str(v.get('accession',''))
            if re.fullmatch(r'GSE\d+',a):hits.append({'accession':a,'title':str(v.get('title',''))[:350],'organism':str(v.get('taxon',''))[:100],'registered_samples':v.get('n_samples'),'url':'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc='+a})
    return {'query':query,'reported_hits':int(s['count']),'screened_candidates':hits,'search_sha256':digest(raw),'note':'Search candidates only. Relevance, cohort overlap, design, processed-data format and permission not yet reviewed.'},'completed' if hits else 'partial'

def api_allowed(url):
    p=urlparse(url);return p.scheme=='https' and p.hostname=='www.ebi.ac.uk' and p.port in (None,443) and not p.username and not p.password and (p.path=='/europepmc/webservices/rest/search' or bool(re.fullmatch(r'/pride/ws/archive/v2/projects/PXD\d{6}',p.path)))
class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):require(api_allowed(newurl),'unapproved redirect');return super().redirect_request(req,fp,code,msg,headers,newurl)
def api(url):
    require(api_allowed(url),'unapproved metadata API')
    for attempt in range(2):
        try:
            with build_opener(SafeRedirect()).open(Request(url,headers={'User-Agent':'PublicResearchBatch/7.0','Accept':'application/json'}),timeout=35) as resp:
                require(api_allowed(resp.geturl()),'unapproved endpoint');raw=resp.read(4*MB+1);require(0<len(raw)<=4*MB,'metadata size limit');return json.loads(raw),digest(raw)
        except (HTTPError,URLError,OSError) as e:
            if attempt or isinstance(e,HTTPError) and e.code not in {408,429,500,502,503,504}:raise Blocked('metadata endpoint unavailable: '+type(e).__name__+(' '+str(e.code) if isinstance(e,HTTPError) else '')) from e
            time.sleep(2)

def paper_task(t):
    i=t['identifier'];q='PMCID:'+i if i.startswith('PMC') else 'DOI:"'+i+'"';url='https://www.ebi.ac.uk/europepmc/webservices/rest/search?'+urlencode({'query':q,'format':'json','resultType':'core','pageSize':5});obj,h=api(url);hits=[r for r in obj.get('resultList',{}).get('result',[]) if (r.get('pmcid','')==i if i.startswith('PMC') else str(r.get('doi','')).lower()==i.lower())];require(len(hits)==1,'unique exact record not established');r=hits[0];text=' '.join(str(r.get(k,'')) for k in ['title','abstractText','accessionNumberList']);ids=sorted(set(re.findall(r'\b(?:GSE\d+|PXD\d{6}|PRJNA\d+|MTBLS\d+|ST\d{6})\b',text)));return {'identifier':i,'title':str(r.get('title',''))[:350],'pmid':r.get('pmid'),'pmcid':r.get('pmcid'),'doi':r.get('doi'),'open_access_flag':r.get('isOpenAccess'),'license_metadata':str(r.get('license',''))[:100],'public_accession_mentions':ids,'source':url,'sha256':h,'note':'Bibliographic metadata and accession mentions only. Not proof of data availability, exact study linkage, or reuse permission.'},'completed'

def rights_task(t):
    a=t['accession'];url='https://www.ebi.ac.uk/pride/ws/archive/v2/projects/'+a;obj,h=api(url);require(obj.get('accession')==a,'PRIDE accession mismatch');lic={k:str(v)[:250] for k,v in obj.items() if re.search(r'licen[cs]e|reuse',k,re.I) and isinstance(v,(str,int,bool))};return {'accession':a,'title':str(obj.get('title',''))[:350],'publication_date':obj.get('publicationDate'),'explicit_license_fields':lic,'metadata_sha256':h,'source':url,'quantification_allowed':False,'note':'Repository metadata only. Even an explicit license field needs separate scoped review; no abundance or raw files downloaded.'},'completed' if lic else 'partial'

TIERS={'matrix':'depth_stratified_codetection','group':'library_depth_descriptive','reuse':'prior_aggregate_robustness','crc':'paired_donor_composition','geo':'public_metadata','discover':'candidate_dataset_discovery','paper':'public_bibliographic_metadata','rights':'repository_rights_metadata'}
def run(t,root,out):
    out.mkdir(parents=True,exist_ok=True);k=t['kind'];r={'id':t['id'],'kind':k,'task_sha256':task_hash(t),'status':'blocked','evidence_tier':'none','metrics':{}}
    try:
        status='completed'
        if k=='matrix':m,status=matrix_task(t,out)
        elif k=='group':m,status=group_task(t,root,out)
        elif k=='reuse':m,status=reuse_task(t,root,out)
        elif k=='crc':m=crc_task(t,out)
        elif k=='discover':m,status=discovery(t)
        elif k=='paper':m,status=paper_task(t)
        elif k=='rights':m,status=rights_task(t)
        else:
            a=t['accession'];raw=fetch(geo_url(a),8*MB);x=parse_soft(raw,a);m={'accession':a,'sample_count':x['sample_count'],'supplementary_files':x['supplementary_files'],'pubmed_ids':x['pubmed_ids'],'sha256':digest(raw),'note':'Public inventory, not an independently verified cohort.'}
        r.update(status=status,evidence_tier=TIERS[k],metrics=m)
    except Blocked as e:r['reason']='Blocked: '+str(e)[:200]
    except (HTTPError,URLError,TimeoutError) as e:r['reason']='Network: '+type(e).__name__
    except Exception as e:r.update(status='failed',reason=type(e).__name__+': '+str(e)[:150])
    (out/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({k:r.get(k) for k in ('id','status','evidence_tier','reason')}));return r

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);q=s.add_parser('plan');q.add_argument('--group',choices=['reuse','matrix','network','group'],required=True);q=s.add_parser('run');q.add_argument('--id',required=True);q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);q=s.add_parser('collect');q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);a=p.parse_args();ts=registry()
    if a.cmd=='plan':print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in ts if (t['kind'] in NETWORK if a.group=='network' else t['kind']==a.group)]},separators=(',',':')));return 0
    if a.cmd=='run':return int(run(next(t for t in ts if t['id']==a.id),a.input,a.out)['status']=='failed')
    c=collect(ts,a.input,a.out);p=a.out/'summary.md';p.write_text(p.read_text().replace('V5 public research batch','V7 public research batch'));return int(c['failed']>0 or c['missing_or_invalid']>0)
if __name__=='__main__':sys.exit(main())
