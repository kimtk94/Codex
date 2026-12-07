"""Bounded, public-only research checks; technical success != scientific validation."""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
CHECKPOINTS = dict(enumerate(('source identity','public data inventory','download','integrity','sample matching','data QC','candidate analysis','exploratory differential analysis','pathway analysis','external replication','statistical validity','interpretation review'),1))
KINDS = {'geo','pubmed','pmc','doi','wilson','carrier','paired_expression','geo_sample_qc'}
HOSTS = {'www.ncbi.nlm.nih.gov','eutils.ncbi.nlm.nih.gov','ftp.ncbi.nlm.nih.gov','api.crossref.org'}
STATUS = {'passed','blocked','failed','not_applicable','not_run'}

class Blocked(Exception): pass

def require(ok, msg):
    if not ok: raise Blocked(msg)

def validate_url(url):
    p=urlparse(url)
    require(p.scheme=='https' and p.hostname in HOSTS and p.port in (None,443) and not p.username and not p.password,'unapproved public-data URL')
    return url

class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

OPENER=build_opener(SafeRedirect())

def fetch(url, limit=2*1024*1024):
    validate_url(url)
    for attempt in range(2):
        try:
            with OPENER.open(Request(url,headers={'User-Agent':'PublicResearchBatch/1.0 (bounded academic metadata checks)'}),timeout=25) as resp:
                validate_url(resp.geturl())
                size=resp.headers.get('Content-Length')
                require(not size or int(size)<=limit,'response exceeds byte budget')
                data=resp.read(limit+1)
                require(0<len(data)<=limit,'empty response or byte budget exceeded')
                return data
        except (HTTPError,URLError,TimeoutError,OSError) as e:
            if isinstance(e,HTTPError) and e.code not in (408,429,500,502,503,504): raise Blocked(f'HTTP {e.code}') from e
            if attempt: raise Blocked(f'network unavailable ({type(e).__name__})') from e
            time.sleep(2)


def load_registry(path):
    obj=json.loads(Path(path).read_text(encoding='utf-8'))
    assert obj['schema_version']==1
    tasks=obj['tasks']
    assert 1<=len(tasks)<=256,'registry limit 256'
    ids=set()
    for t in tasks:
        assert re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}',t['id']) and t['id'] not in ids,'duplicate/invalid task id'
        ids.add(t['id']); assert t['kind'] in KINDS
        if 'revision' in t: assert type(t['revision']) is int and t['revision']>=1
        assert set(t)<= {'id','kind','source','accession','pmid','pmcid','doi','expected','counts','probabilities','targets','confidence','genes','series','mode','revision'},'unexpected registry field'
        assert t['source'].startswith('https://'),'source required'
        if t['kind'] in {'geo','paired_expression'}: assert re.fullmatch(r'GSE\d+',t['accession'])
        if t['kind']=='pubmed': assert re.fullmatch(r'\d+',t['pmid'])
        if t['kind']=='pmc': assert re.fullmatch(r'PMC\d+',t['pmcid'])
        if t['kind']=='doi': assert re.fullmatch(r'10\.\d{4,9}/[^\s]+',t['doi'])
        if t['kind']=='paired_expression': assert t['accession']=='GSE184869','only reviewed matrix adapter supported'
        if t['kind']=='geo_sample_qc':
            assert re.fullmatch(r'GSM\d+',t['accession']) and re.fullmatch(r'GSE\d+',t['series']) and t['mode'] in {'spatial','single_cell'}
            assert isinstance(t['genes'],list) and len(t['genes'])<=32 and len(set(t['genes']))==len(t['genes'])
    return tasks


def geo_url(accession,all_samples=False):
    return 'https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?'+urlencode({'acc':accession,'targ':'all' if all_samples else 'self','form':'text','view':'brief'})


def parse_soft(data, accession):
    fields=defaultdict(list); samples={}; sample=None
    for line in data.decode('utf-8','replace').splitlines():
        if line.startswith('^SAMPLE = '):
            sample=line.split(' = ',1)[1].strip(); continue
        if line.startswith('^'):
            sample=None
        if ' = ' not in line: continue
        key,value=line.split(' = ',1); value=value.strip()
        if key.startswith('!Series_'): fields[key].append(value)
        if sample and key=='!Sample_title':
            require(sample not in samples,'duplicate sample title record')
            samples[sample]=value
    require(fields.get('!Series_geo_accession')==[accession] or (f'^SERIES = {accession}' in data.decode('utf-8','replace') and fields.get('!Series_title')),'GEO series identity not established')
    ids=fields.get('!Series_sample_id',[])
    require(ids and all(re.fullmatch(r'GSM\d+',s) for s in ids) and len(set(ids))==len(ids),'sample IDs absent or duplicated')
    files=[x.rsplit('/',1)[-1] for x in fields.get('!Series_supplementary_file',[]) if x.upper()!='NONE']
    return {'sample_count':len(ids),'sample_ids':ids,'supplementary_files':files,'titles':samples,'pubmed_ids':fields.get('!Series_pubmed_id',[])}


def decode_pair(title):
    for prefix,pattern in [('RCS',r'(\d+)([MP])_RCS'),('MAYO',r'MAYO_B([MP])_(\d+)'),('B',r'B([MP])([\d-]+)')]:
        m=re.fullmatch(pattern,title)
        if m:
            case,kind=m.groups() if prefix=='RCS' else (m[2],m[1])
            return (prefix,case),kind
    raise Blocked('unrecognized sample title; manual review required')


def pair_samples(titles,ids,expected):
    require(set(titles)==set(ids) and len(set(titles.values()))==len(ids),'GEO sample title coverage/uniqueness mismatch')
    pairs=defaultdict(dict)
    for gsm,title in titles.items():
        case,kind=decode_pair(title)
        require(kind not in pairs[case],'duplicate patient-condition')
        pairs[case][kind]=(gsm,title)
    require(len(pairs)==expected and all(set(x)=={'P','M'} for x in pairs.values()),'incomplete or unexpected pair count')
    return [pairs[k] for k in sorted(pairs)]


def reviewed_public_pairs(ids, path=None):
    # T01 transcribed public GEO titles; live series membership must agree.
    path=Path(path) if path else ROOT/'gse184869_public_pairs.csv'
    raw=path.read_bytes(); rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8'))))
    require(len(rows)==45,'reviewed public manifest must have 45 rows')
    titles={}
    for r in rows:
        for k in ('primary','metastatic'):
            gsm,title=r[k+'_GSM'],r[k+'_title']
            require(re.fullmatch(r'GSM\d+',gsm) and gsm not in titles,'invalid or duplicate reviewed GSM')
            require(decode_pair(title)[1]==('P' if k=='primary' else 'M'),'reviewed pair orientation mismatch')
            titles[gsm]=title
        require(decode_pair(r['primary_title'])[0]==decode_pair(r['metastatic_title'])[0],'reviewed pair case mismatch')
    return pair_samples(titles,ids,45),hashlib.sha256(raw).hexdigest()


def bh(pvalues):
    n=len(pvalues); out=[0.0]*n; running=1.0
    for rank,i in reversed(list(enumerate(sorted(range(n),key=pvalues.__getitem__),1))):
        running=min(running,pvalues[i]*n/rank,1.0); out[i]=running
    return out


def wilson(k,n):
    assert isinstance(k,int) and isinstance(n,int) and 0<=k<=n and n>0
    z=1.959963984540054; p=k/n; den=1+z*z/n
    center=(p+z*z/(2*n))/den; delta=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return {'k':k,'n':n,'proportion':p,'ci95_low':max(0,center-delta),'ci95_high':min(1,center+delta)}


def carrier_size(k,p,confidence):
    from scipy.stats import binom
    assert k>0 and 0<p<1 and 0<confidence<1
    lo=hi=k
    while binom.sf(k-1,hi,p)<confidence:
        hi*=2; assert hi<=10_000_000,'sample-size bound exceeded'
    while lo<hi:
        mid=(lo+hi)//2
        if binom.sf(k-1,mid,p)>=confidence: hi=mid
        else: lo=mid+1
    assert binom.sf(k-1,lo,p)>=confidence and binom.sf(k-1,lo-1,p)<confidence
    return lo


def analyze_matrix(raw,pairs,expected_rows,outdir,candidates):
    import numpy as np
    from openpyxl import load_workbook
    from scipy.stats import ttest_1samp
    import zipfile
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(sum(x.file_size for x in z.infolist())<=300*1024*1024,'XLSX expansion budget exceeded')
        require(z.testzip() is None,'XLSX CRC mismatch')
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True)
    try:
        matches=[]
        for ws in book.worksheets:
            ws.reset_dimensions()
            for rownum,row in enumerate(ws.iter_rows(min_row=1,max_row=10,values_only=True),1):
                vals=[str(x).strip() if x is not None else '' for x in row]
                cols=[]
                for pair in pairs:
                    indices=[]
                    for kind in ['P','M']:
                        gsm,title=pair[kind]
                        found=[i for i,v in enumerate(vals) if v in {gsm,title}]
                        if len(found)!=1: break
                        indices.append(found[0])
                    if len(indices)!=2: break
                    cols.append(indices)
                if len(cols)==len(pairs) and len({i for p in cols for i in p})==2*len(pairs): matches.append((ws,rownum,vals,cols))
        require(len(matches)==1,'unique exact matrix header/sample match not established')
        ws,rownum,headers,cols=matches[0]
        gene_cols=[i for i,x in enumerate(headers) if re.sub(r'[^a-z0-9]','',x.lower()) in {'gene','genename','genesymbol','symbol','geneid','ensemblgeneid','ensemblid','externalgenename','hgncsymbol'}]
        require(gene_cols,'no reviewed gene identifier column')
        # Prefer explicit symbols for candidate reporting; unique identifiers are mandatory.
        gene_col=next((i for i in gene_cols if 'symbol' in headers[i].lower()),gene_cols[0])
        seen=set(); names=[]; diffs=[]; dropped=0
        for row in ws.iter_rows(min_row=rownum+1,values_only=True):
            if not any(v is not None for v in row): continue
            require(gene_col<len(row) and row[gene_col] is not None,'missing gene identifier')
            name=str(row[gene_col]).strip(); require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]*',name) and name not in seen,'invalid or duplicate gene identifiers')
            seen.add(name)
            try: d=[float(row[m])-float(row[p]) for p,m in cols]
            except (ValueError,TypeError,IndexError): dropped+=1; continue
            if not all(math.isfinite(v) for v in d) or max(d)==min(d): dropped+=1; continue
            names.append(name); diffs.append(d)
        require(len(seen)==expected_rows,f'gene row count mismatch: {len(seen)} vs {expected_rows}')
        require(len(names)>=0.9*expected_rows,'too many non-finite/constant rows')
        arr=np.asarray(diffs,dtype=float); tests=ttest_1samp(arr,0,axis=1)
        ps=[float(x) for x in tests.pvalue]; require(all(math.isfinite(p) and 0<=p<=1 for p in ps),'nonfinite p values')
        qs=bh(ps); means=arr.mean(axis=1); sd=arr.std(axis=1,ddof=1)
        rows=[(name,float(mu),float(mu/s),p,q,len(pairs)) for name,mu,s,p,q in zip(names,means,sd,ps,qs)]
        rows.sort(key=lambda r:(r[4],r[0]))
        with (outdir/'gene_statistics.csv').open('w',newline='',encoding='utf-8') as f:
            w=csv.writer(f);w.writerow(['gene_id','mean_paired_log2_difference_M_minus_P','paired_dz','p_value','bh_fdr','pairs']);w.writerows(rows)
        lookup={r[0]:r for r in rows}; cand={g:dict(zip(['gene_id','mean_difference','dz','p','fdr','pairs'],lookup[g])) for g in candidates if g in lookup}
        return {'gene_rows':len(seen),'tested_genes':len(names),'excluded_genes':dropped,'matched_pairs':len(pairs),'bh_fdr_lt_0_05':sum(q<.05 for q in qs),'candidates':cand,'candidate_ids_missing':[g for g in candidates if g not in lookup]}
    finally: book.close()


def run_task(task,outdir):
    outdir.mkdir(parents=True,exist_ok=True)
    cp={f'CP{i:02}':{'status':'not_run','detail':name} for i,name in CHECKPOINTS.items()}
    result={'schema_version':1,'id':task['id'],'kind':task['kind'],'source':task['source'],'status':'blocked','evidence_tier':'none','checkpoints':cp,'metrics':{},'next_action':'review unresolved checks'}
    current=1
    def mark(i,status,detail):
        nonlocal current
        current=i; cp[f'CP{i:02}']={'status':status,'detail':detail}
    def skip(*nums):
        for i in nums: mark(i,'not_applicable','outside this adapter scope')
    try:
        kind=task['kind']
        if kind in {'pubmed','pmc','doi'}:
            if kind=='doi':
                from urllib.parse import quote
                mark(1,'not_run','fetch Crossref DOI metadata')
                entry=json.loads(fetch('https://api.crossref.org/works/'+quote(task['doi'],safe='/'))).get('message',{})
                require(entry.get('DOI','').casefold()==task['doi'].casefold() and entry.get('title'),'Crossref DOI identity not confirmed')
                result['metrics']={'doi':entry['DOI'],'title':entry['title'][0],'publication_date':entry.get('published',{}).get('date-parts')}
            else:
                mark(1,'not_run','fetch NCBI bibliographic metadata')
                db='pubmed' if kind=='pubmed' else 'pmc'; ident=task['pmid'] if kind=='pubmed' else task['pmcid'][3:]
                url='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?'+urlencode({'db':db,'id':ident,'retmode':'json'})
                data=json.loads(fetch(url)); entry=data.get('result',{}).get(ident,{})
                require(str(entry.get('uid'))==ident and entry.get('title'),'NCBI record identity not confirmed')
                result['metrics']={'identifier':task['pmid'] if kind=='pubmed' else task['pmcid'],'title':entry['title'],'publication_date':entry.get('pubdate')}
            mark(1,'passed','bibliographic identifier confirmed'); result['evidence_tier']='bibliographic_metadata'; skip(*range(2,12)); mark(12,'not_run','full text, author claims and follow-up need human review')
        elif kind in {'wilson','carrier'}:
            mark(1,'not_run','source reference supplied; source values not independently re-extracted in this run')
            skip(*range(2,11)); mark(11,'not_run','calculate aggregate feasibility')
            if kind=='wilson': result['metrics']={'estimates':[{'label':x['label'],**wilson(x['k'],x['n'])} for x in task['counts']]}
            else: result['metrics']={'minimum_n':[{'carrier_probability':p,'target_carriers':k,'minimum_n':carrier_size(k,p,task['confidence'])} for p in task['probabilities'] for k in task['targets']],'confidence':task['confidence']}
            mark(11,'passed','computed from supplied published counts or explicit assumptions'); result['evidence_tier']='aggregate_calculation'; mark(12,'not_run','not association evidence or formal replication')
        elif kind=='geo_sample_qc':
            from matrix_qc import run_sample_qc
            run_sample_qc(task,result,mark,fetch,require)
        else:
            a=task['accession']; mark(1,'not_run','fetch GEO series-only metadata')
            meta=parse_soft(fetch(geo_url(a),8*1024*1024),a)
            mark(1,'passed','GEO identity confirmed'); mark(2,'passed','public sample IDs and supplementary file inventory retrieved')
            result['metrics']={k:meta[k] for k in ['sample_count','supplementary_files','pubmed_ids']}; result['evidence_tier']='public_metadata'
            if 'expected' in task: require(meta['sample_count']==task['expected'],'registered sample count differs from reviewed count')
            if kind=='geo':
                mark(5,'passed','unique registered GSM IDs; not independent patient count'); skip(3,4,6,7,8,9,10,11); mark(12,'not_run','review assay, file formats, patient labels and analysis plan')
            else:
                mark(5,'not_run','verify live series membership against reviewed public title manifest'); pairs,manifest_hash=reviewed_public_pairs(meta['sample_ids']); result['metrics']['public_pair_manifest_sha256']=manifest_hash; mark(5,'passed','45 title-derived pairs; live series GSM membership matches reviewed public manifest; matrix headers still to be checked')
                filename='GSE184869_rna_seq_batch_corrected_log2_TMM_normalised_CPM_protein_coding_genes.xlsx'
                mark(3,'not_run','download only publicly released processed XLSX'); require(filename in meta['supplementary_files'],'reviewed supplementary filename not listed')
                url=f'https://ftp.ncbi.nlm.nih.gov/geo/series/GSE184nnn/{a}/suppl/{filename}'
                raw=fetch(url,32*1024*1024); mark(3,'passed','processed data retrieved'); mark(4,'not_run','local SHA256 computed; XLSX CRC still to be checked')
                result['metrics'].update({'download_bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}); mark(6,'not_run','validate matrix and exact sample headers')
                result['metrics'].update(analyze_matrix(raw,pairs,16714,outdir,task['genes']))
                mark(4,'passed','local SHA256 and XLSX CRC (not publisher checksum)'); mark(6,'passed','exact 90-column match, expected gene rows and finite paired differences'); mark(7,'passed' if not result['metrics']['candidate_ids_missing'] else 'blocked','candidate results only for exact gene IDs present'); mark(8,'passed','exploratory paired t tests of already log2-normalized values'); mark(11,'passed','BH across all tested genes; patient pairs as replicates'); result['evidence_tier']='processed_expression_analysis'; mark(9,'not_run','gene sets not preregistered'); mark(10,'not_run','independent replication not run'); mark(12,'not_run','bulk data do not establish spatial or TNBC-specific effects')
        result['status']='completed' if all(x['status'] not in {'blocked','failed'} for x in cp.values()) else 'partial'
    except Blocked as e:
        mark(current,'blocked',str(e)); result['status']='blocked' if result['evidence_tier']=='none' else 'partial'
    except Exception as e:
        mark(current,'failed',type(e).__name__+': '+str(e)[:160]); result['status']='failed'
    result['next_action']='; '.join(f'{key} {x["detail"]}' for key,x in cp.items() if x['status'] in {'blocked','failed','not_run'})
    result['task_sha256']=hashlib.sha256(json.dumps(task,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    (outdir/'result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    return result


def summarize(tasks,indir,outdir):
    outdir.mkdir(parents=True,exist_ok=True); found=defaultdict(list)
    for p in indir.rglob('result.json'):
        try: r=json.loads(p.read_text(encoding='utf-8')); found[r['id']].append(r)
        except Exception: continue
    rows=[]; counts=Counter(); cpcounts=Counter(); tiers=Counter(); retry=[]
    for t in tasks:
        candidates=found.get(t['id'],[]); expected_hash=hashlib.sha256(json.dumps(t,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        valid=len(candidates)==1 and candidates[0].get('task_sha256')==expected_hash and set(candidates[0].get('checkpoints',{}))=={f'CP{i:02}' for i in CHECKPOINTS} and all(x.get('status') in STATUS for x in candidates[0]['checkpoints'].values()) and candidates[0].get('status') in {'completed','partial','blocked','failed'}
        r=candidates[0] if valid else {'id':t['id'],'status':'missing_or_invalid','evidence_tier':'none','checkpoints':{f'CP{i:02}':{'status':'not_run','detail':'missing or invalid artifact'} for i in CHECKPOINTS},'next_action':'rerun: missing, duplicate or incompatible result'}
        rows.append(r); counts[r['status']]+=1; tiers[r['evidence_tier']]+=1; cpcounts.update(x['status'] for x in r['checkpoints'].values())
        if r['status']!='completed': retry.append(t['id'])
    payload={'registered':len(tasks),'valid_results':len(tasks)-counts['missing_or_invalid'],'status_counts':dict(counts),'checkpoint_counts':dict(cpcounts),'evidence_tiers':dict(tiers),'retry_task_ids':retry,'results':rows}
    (outdir/'summary.json').write_text(json.dumps(payload,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (outdir/'retry_ids.json').write_text(json.dumps(retry)+'\n',encoding='utf-8')
    with (outdir/'summary.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.writer(f); w.writerow(['task','status','evidence_tier','passed_checkpoints','blocked_checkpoints','next_action']);w.writerows((r['id'],r['status'],r['evidence_tier'],sum(x['status']=='passed' for x in r['checkpoints'].values()),sum(x['status']=='blocked' for x in r['checkpoints'].values()),r['next_action']) for r in rows)
    lines=['# Public research batch',f"Registered: {len(tasks)} | Valid results: {payload['valid_results']}",f'Status: {dict(counts)}',f'Evidence tiers: {dict(tiers)}','', '| Task | Status | Evidence |','|---|---|---|']+[f"| {r['id']} | {r['status']} | {r['evidence_tier']} |" for r in rows]
    lines+=['','Completed means adapter execution, not scientific validation. Missing results never count as completion.','Retry IDs: '+', '.join(retry)]
    (outdir/'summary.md').write_text('\n'.join(lines)+'\n',encoding='utf-8'); return payload


def main():
    p=argparse.ArgumentParser(); p.add_argument('--registry',default=str(ROOT/'registry.json')); sub=p.add_subparsers(dest='cmd',required=True)
    plan=sub.add_parser('plan'); plan.add_argument('--ids',default=''); plan.add_argument('--out',type=Path,required=True)
    run=sub.add_parser('run'); run.add_argument('--id',required=True); run.add_argument('--out',type=Path,required=True)
    summary=sub.add_parser('summarize'); summary.add_argument('--plan',type=Path,required=True); summary.add_argument('--input',type=Path,required=True); summary.add_argument('--out',type=Path,required=True)
    a=p.parse_args(); tasks=load_registry(a.registry); index={t['id']:t for t in tasks}
    if a.cmd=='plan':
        ids=[x.strip() for x in a.ids.split(',') if x.strip()] or list(index)
        assert len(ids)<=64 and len(ids)==len(set(ids)) and set(ids)<=set(index),'unknown/duplicate requested IDs or batch limit exceeded'
        chosen=[index[i] for i in ids]; a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(chosen),encoding='utf-8');print(json.dumps({'include':[{'id':i,'kind':index[i]['kind']} for i in ids]},separators=(',',':')))
    elif a.cmd=='run':
        r=run_task(index[a.id],a.out);print(json.dumps({'id':r['id'],'status':r['status'],'evidence_tier':r['evidence_tier']}));return 1 if r['status']=='failed' else 0
    else:
        selected=json.loads(a.plan.read_text(encoding='utf-8')); require(all(index.get(t['id'])==t for t in selected),'plan differs from registry'); r=summarize(selected,a.input,a.out); print(json.dumps(r['status_counts']));return 1 if r['status_counts'].get('missing_or_invalid',0) or r['status_counts'].get('failed',0) else 0
    return 0

if __name__=='__main__': sys.exit(main())
