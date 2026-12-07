"""Independent exploratory follow-up tasks; no sample-level values in artifacts.
All claims are adapter-scoped and require review. Registry contains public IDs only.
"""
import argparse, csv, gzip, hashlib, io, json, math, re, tarfile, zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from urllib.parse import urlencode, urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler
from xml.etree import ElementTree as ET
import numpy as np
from scipy.stats import t as student_t, ttest_ind, ttest_1samp, mannwhitneyu
from engine import bh, require, Blocked, fetch, geo_url, parse_soft
from interpretation import (load_parent, marker_analysis, hgnc_mapping, parse_reactome,
                            ora, write_rows, HGNC_URL, REACTOME_URL, PARENT_STATS_SHA)
from matrix_qc import gzread
ROOT=Path(__file__).resolve().parent
MB=1024*1024
TMT_URL='https://media.springernature.com/original/springer-static/esm/art%3A10.1186%2Fs13059-026-04053-7/MediaObjects/13059_2026_4053_MOESM2_ESM.xlsx'
PARENT_KINDS={'markers','mapping','panel','ora','ranked','sensitivity'}
ANNOT_KINDS={'mapping','panel','ora','ranked'}

def registry():
    doc=json.loads((ROOT/'followup_registry.json').read_text()); require(doc['schema_version']==1,'registry version'); tasks=doc['tasks']
    require(0<len(tasks)<=64,'registry budget'); seen=set()
    for t in tasks:
        require(re.fullmatch(r'[a-z0-9-]{1,64}',t['id']) and t['id'] not in seen,'task ID invalid or duplicate');seen.add(t['id'])
        k=t['kind']; require(k in PARENT_KINDS|{'bulk','paper','bioproject','tmt'},'unsupported kind')
        if k=='panel': require(1<=len(t['genes'])<=30 and len(set(t['genes']))==len(t['genes']) and all(re.fullmatch(r'[A-Z0-9-]+',g) for g in t['genes']),'invalid panel')
        if k=='ora': require(t['effect'] in (.25,.5,1.0),'invalid sensitivity threshold')
        if k=='bulk': require(t['accession'] in {'GSE159151','GSE288479'},'unreviewed bulk accession')
        if k=='paper': require(re.fullmatch(r'PMC\d+',t['pmcid']),'invalid PMCID')
        if k=='bioproject': require(t['accession'] in {'PRJNA1422844','PRJNA1422845'},'unreviewed BioProject')
    return tasks

def allowed(url):
    p=urlparse(url)
    return (p.scheme=='https' and p.port in (None,443) and not p.username and not p.password and
      (url in {HGNC_URL,REACTOME_URL,TMT_URL} or
       (p.hostname=='www.ebi.ac.uk' and re.fullmatch(r'/europepmc/webservices/rest/PMC\d+/fullTextXML',p.path) and not p.query)))
class Redirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        require(allowed(newurl),'unapproved redirect');return super().redirect_request(req,fp,code,msg,headers,newurl)
def bounded(url,limit):
    require(allowed(url),'unapproved source URL')
    with build_opener(Redirect()).open(Request(url,headers={'User-Agent':'PublicResearchBatch/3.1'}),timeout=40) as r:
        require(allowed(r.geturl()),'unexpected final URL'); raw=r.read(limit+1)
    require(0<len(raw)<=limit,'source exceeds byte budget or empty');return raw

def digest(raw):return hashlib.sha256(raw).hexdigest()
def prepare(out):
    out.mkdir(parents=True,exist_ok=True); summary={}
    for name,url,limit,parser in [('hgnc',HGNC_URL,24*MB,hgnc_mapping),('reactome',REACTOME_URL,8*MB,parse_reactome)]:
        try:
            raw=bounded(url,limit); parsed=parser(raw)
            if name=='reactome': parsed={k:[v[0],sorted(v[1])] for k,v in parsed.items()}
            dest=out/(name+'.json');dest.write_text(json.dumps(parsed,sort_keys=True),encoding='utf-8')
            summary[name]={'status':'completed','url':url,'sha256':digest(raw),'derived_sha256':digest(dest.read_bytes()),'records':len(parsed)}
        except Exception as e:summary[name]={'status':'blocked','url':url,'reason':str(e)[:200]}
    (out/'manifest.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary))

def annotation(root,name):
    manifest=json.loads((root/'manifest.json').read_text());m=manifest.get(name,{})
    require(m.get('status')=='completed',name+' unavailable: '+m.get('reason','missing manifest'))
    raw=(root/(name+'.json')).read_bytes();require(digest(raw)==m['derived_sha256'],'annotation integrity mismatch')
    value=json.loads(raw)
    return ({k:(v[0],set(v[1])) for k,v in value.items()} if name=='reactome' else value),m

def panels(rows,mapping,genes):
    rev={s:g for g,s in mapping.items()}; out=[]
    for gene in genes:
        gid=rev.get(gene); r=rows.get(gid)
        if not r:
            out.append({'symbol':gene,'gene_id':gid or '', 'status':'unmapped_or_unmeasured','mean_difference':None,'dz':None,'p':None,'fdr':None,'ci95_low':None,'ci95_high':None});continue
        d,z=r['mean_difference'],r['dz']; half=abs(d/z)/math.sqrt(45)*student_t.ppf(.975,44) if z else None
        out.append({'symbol':gene,'gene_id':gid,'status':'measured','mean_difference':d,'dz':z,'p':r['p'],'fdr':r['fdr'],'ci95_low':d-half if half is not None else None,'ci95_high':d+half if half is not None else None})
    return out

def ranked(rows,mapping,sets):
    by={mapping[g]:r['dz'] for g,r in rows.items() if g in mapping}; require(len(by)>=.8*len(rows),'mapping below 80%')
    universe=set(by);out=[]
    # Competitive rank test (not sample-permutation GSEA); ignores inter-gene correlation.
    for pid,(name,genes) in sorted(sets.items()):
        g=genes&universe
        if not 10<=len(g)<=500 or len(g)==len(universe):continue
        a=[by[x] for x in sorted(g)]; b=[by[x] for x in sorted(universe-g)]; u,p=mannwhitneyu(a,b,alternative='two-sided',method='asymptotic')
        out.append({'pathway_id':pid,'pathway_name':name,'measured_genes':len(g),'rank_biserial':float(2*u/(len(a)*len(b))-1),'p':float(p)})
    require(out,'no pathways eligible');
    for r,q in zip(out,bh([r['p'] for r in out])):r['fdr']=q
    return sorted(out,key=lambda r:(r['fdr'],r['pathway_id']))

def sensitivity(rows):
    out=[]
    for q in (.01,.05,.1):
        for e in (0,.25,.5,1):
            sig=[r for r in rows.values() if r['fdr']<q and abs(r['mean_difference'])>=e]
            out.append({'fdr_cutoff':q,'absolute_mean_difference_cutoff':e,'higher':sum(r['mean_difference']>0 for r in sig),'lower':sum(r['mean_difference']<0 for r in sig),'total':len(sig)})
    return out

def paper_data(pmcid):
    url=f'https://www.ebi.ac.uk/europepmc/webservices/rest/{pmcid}/fullTextXML';raw=bounded(url,12*MB)
    require(b'<!ENTITY' not in raw.upper(),'XML entities unsupported'); root=ET.fromstring(raw)
    ids={''.join(x.itertext()).strip() for x in root.findall('.//article-id') if x.get('pub-id-type') in ('pmc','pmcid')}
    require(pmcid in ids or pmcid[3:] in ids,'article identity not verified')
    sections=[]
    for x in root.findall('.//sec'):
        title=x.find('title'); title=' '.join(title.itertext()) if title is not None else ''
        if x.get('sec-type','').lower() in ('data-availability','data-availability-statement') or re.search(r'data (?:and code )?availability|availability of data',title,re.I): sections.append(' '.join(x.itertext()))
    for x in root.findall('.//custom-meta'):
        name=x.findtext('meta-name','');
        if 'data availability' in name.lower():sections.append(' '.join(x.itertext()))
    require(sections,'explicit data availability section not found')
    text=' '.join(sections)
    acc=sorted(set(re.findall(r'\b(?:GSE\d+|GSM\d+|PRJNA\d+|PRJEB\d+|SRP\d+|ERP\d+|PXD\d+|PDC\d+|MTBLS\d+|ST\d{6,}|phs\d+(?:\.v\d+\.p\d+)?)\b',text)))
    return {'pmcid':pmcid,'source_url':url,'source_sha256':digest(raw),'availability_sections':len(sections),'explicit_accessions':acc,'controlled_or_request_language':bool(re.search(r'controlled access|upon (?:reasonable )?request|on request|restricted access',text,re.I)),'note':'Identifiers extracted only from data availability sections; access and relevance require confirmation. No text/contact details exported.'}

def bioproject(a):
    base='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    d=json.loads(fetch(base+'esearch.fcgi?'+urlencode({'db':'bioproject','term':a+'[Project Accession]','retmode':'json','retmax':3})))['esearchresult']; require(d['count']=='1' and len(d['idlist'])==1,'unique BioProject search result not established')
    uid=d['idlist'][0];entry=json.loads(fetch(base+'esummary.fcgi?'+urlencode({'db':'bioproject','id':uid,'retmode':'json'})))['result'][uid]
    require(str(entry.get('project_acc',''))==a or str(entry.get('accession',''))==a or a in [str(v) for v in entry.values() if isinstance(v,str)],'BioProject identity not confirmed')
    return {'accession':a,'title':entry.get('project_title',entry.get('title','')),'record_id':uid,'source':'https://www.ncbi.nlm.nih.gov/bioproject/'+a,'note':'Public record only; no raw or controlled-access sequences retrieved.'}

def numeric_counts(raw):
    """Accept only nonnegative integer gene count table with unique IDs."""
    rd=csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t'); head=next(rd); require(len(head)>=2 and len(set(head[1:]))==len(head)-1,'ambiguous count header');ids=[];data=[];seen=set()
    for row in rd:
        if not row:continue
        require(len(row)==len(head) and row[0] and row[0] not in seen and re.fullmatch(r'[A-Za-z0-9_.:-]+',row[0]),'bad/duplicate gene ID or row width')
        require(all(re.fullmatch(r'\d+',x) and len(x)<=10 for x in row[1:]),'matrix not integer counts')
        seen.add(row[0]);ids.append(row[0]);data.append([int(v) for v in row[1:]])
        require(len(ids)<=100000,'gene count budget')
    require(len(ids)>=100,'too few genes');return head[1:],ids,np.array(data,dtype=np.int64)

def bulk_stats(ids,counts,groups,paired,outdir):
    require(counts.shape[1]==len(groups) and counts.shape[0]==len(ids),'count dimension mismatch')
    libs=counts.sum(axis=0); require(np.all(libs>0),'zero library'); x=np.log2((counts+.5)/(libs+1)*1e6)
    # Exploratory logCPM test, no count-model or causal claim. Filter low counts before testing.
    keep=(counts>=10).sum(axis=1)>=min(3,counts.shape[1]);x=x[keep]; names=np.asarray(ids)[keep]
    require(len(names)>=100,'insufficient expressed genes after filter')
    results=[]
    if paired:
        pairs=defaultdict(dict)
        for i,(case,label) in enumerate(groups): require(label not in pairs[case],'duplicate case/condition');pairs[case][label]=i
        require(len(pairs)>=3 and all(set(v)=={'A','B'} for v in pairs.values()),'incomplete pairs or fewer than 3 matched pairs'); pairs=list(pairs.values())
        delta=x[:,[v['B'] for v in pairs]]-x[:,[v['A'] for v in pairs]]; eff=delta.mean(axis=1); p=ttest_1samp(delta,0,axis=1).pvalue;n=len(pairs)
    else:
        a=[i for i,(_,g) in enumerate(groups) if g=='A'];b=[i for i,(_,g) in enumerate(groups) if g=='B']; require(len(a)==len(b)==3,'expected three replicates each'); eff=x[:,b].mean(axis=1)-x[:,a].mean(axis=1);p=ttest_ind(x[:,b],x[:,a],axis=1,equal_var=False).pvalue;n=6
    good=np.isfinite(p)&np.isfinite(eff); require(good.sum()>=100,'insufficient finite tests')
    for name,e,pv,q in zip(names[good],eff[good],p[good],bh(p[good].tolist())):results.append({'gene_id':str(name),'mean_logcpm_difference_B_minus_A':float(e),'p':float(pv),'fdr':float(q)})
    results.sort(key=lambda r:(r['fdr'],r['gene_id']));write_rows(outdir/'gene_statistics.csv',results)
    return {'features':len(ids),'samples':len(groups),'tested_genes':len(results),'fdr_lt_05':sum(r['fdr']<.05 for r in results),'replicates_or_pairs':n,'library_total_range':[int(libs.min()),int(libs.max())],'method':'exploratory logCPM '+('paired t-test' if paired else 'Welch t-test')+'; BH across finite filtered tests; no independent replication.'}

def bulk(task,outdir):
    a=task['accession']; meta=parse_soft(fetch(geo_url(a),8*MB),a)
    root='https://ftp.ncbi.nlm.nih.gov/geo/series/'+a[:-3]+'nnn/'+a+'/suppl/'
    if a=='GSE159151':
        expected=[f'GSM{i}' for i in range(4820420,4820426)];require(set(meta['sample_ids'])==set(expected),'series GSM membership mismatch')
        file=a+'_RAW.tar';require(file in meta['supplementary_files'],'public count archive missing');raw=fetch(root+file,8*MB);members={};total=0
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:*') as t:
            for m in t:
                pp=PurePosixPath(m.name);require(not pp.is_absolute() and '..' not in pp.parts and not m.issym() and not m.islnk(),'unsafe tar path');total+=m.size;require(total<=32*MB,'archive expansion budget')
                match=re.fullmatch(r'(GSM\d+)_[A-Za-z0-9_.-]+\.txt\.gz',pp.name)
                if not m.isfile() or not match:continue
                gsm=match[1];require(gsm in expected and gsm not in members,'unexpected/duplicate count file');members[gsm]=t.extractfile(m).read(m.size+1)
        require(set(members)==set(expected),'incomplete sample archive');counts=[];genes=None
        for gsm in expected:
            hdr,g,mat=numeric_counts(gzread(members[gsm],16*MB,require));require(mat.shape[1]==1,'unreviewed per-sample table format')
            if genes is None: genes=g
            require(set(g)==set(genes),'gene set mismatch between samples');idx={v:i for i,v in enumerate(g)};counts.append(mat[[idx[v] for v in genes],0])
        groups=[(str(i%3),'B' if i<3 else 'A') for i in range(6)]
        metrics=bulk_stats(genes,np.column_stack(counts),groups,False,outdir);metrics.update({'contrast':'glutamine depletion minus repletion, H460 cell-line triplicates (independence assumed)','source_sha256':digest(raw),'source':root+file});return metrics
    file=a+'_raw_counts_All_samples.txt.gz';require(file in meta['supplementary_files'],'public processed counts not listed');raw=fetch(root+file,12*MB);hdr,genes,counts=numeric_counts(gzread(raw,64*MB,require));groups=[];col=[]
    # Public GEO identifies GSM8768576-96 as bulk candidate regions. Exact GSM or exact case-region labels only.
    cases=['06','08','11','13','18','19','20'];lookup={}
    for j,case in enumerate(cases):
        for k,region in enumerate(('DN','GG','S')):
            gsm='GSM'+str(8768576+3*j+k); require(gsm in meta['sample_ids'],'bulk GSM not registered');
            for key in (gsm,f'SMC{case}_{region}',f'SMC{case}-{region}',f'SMC{case}.{region}',f'SMC{case} {region}'):
                lookup[key]=(case,region)
    require(all(h in lookup for h in hdr),'count column labels do not exactly match reviewed bulk manifest')
    seen=set()
    for i,h in enumerate(hdr):
        case,region=lookup[h];require((case,region) not in seen,'duplicate case-region');seen.add((case,region))
        if region in ('GG','S'):groups.append((case,'A' if region=='GG' else 'B'));col.append(i)
    metrics=bulk_stats(genes,counts[:,col],groups,True,outdir);metrics.update({'contrast':'solid minus ground-glass component, title-derived matched patients','source_sha256':digest(raw),'source':root+file});return metrics

def tmt_qc():
    from openpyxl import load_workbook
    raw=bounded(TMT_URL,96*MB)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:require(sum(x.file_size for x in z.infolist())<=512*MB and z.testzip() is None,'workbook integrity/expansion gate')
    book=load_workbook(io.BytesIO(raw),read_only=True,data_only=True); out=[]
    try:
        for ws in book.worksheets:
            if not re.search(r'(?:table\s*)?S[23]\b',ws.title,re.I):continue
            ws.reset_dimensions();rows=0;max_width=0;numeric=0;nonempty=0
            for row in ws.iter_rows(values_only=True):
                if not any(x is not None for x in row):continue
                rows+=1;max_width=max(max_width,len(row));require(rows<=100000 and max_width<=500,'worksheet dimension limit')
                nonempty+=sum(x is not None for x in row);numeric+=sum(isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x) for x in row)
            out.append({'sheet':ws.title,'nonempty_rows':rows,'columns_max':max_width,'numeric_cells':numeric,'nonempty_cells':nonempty})
    finally:book.close()
    require(len(out)==2 and all(x['numeric_cells']>100 for x in out),'reviewed protein/phosphoprotein sheets not uniquely established')
    return {'source':TMT_URL,'source_sha256':digest(raw),'bytes':len(raw),'sheets':out,'note':'Workbook structural QC only; no clinical labels, sample values, or AURKB phosphorylation inference.'}

def run(task,parent,annotations,outdir):
    outdir.mkdir(parents=True,exist_ok=True);r={'id':task['id'],'kind':task['kind'],'status':'blocked','evidence_tier':'none','metrics':{},'source_run_id':'47805641359' if task['kind'] in PARENT_KINDS else None,'task_sha256':digest(json.dumps(task,sort_keys=True,separators=(',',':')).encode())}
    k=task['kind']
    try:
        if k in PARENT_KINDS:
            rows,sha=load_parent(parent);r['parent_sha256']=sha; r['evidence_tier']='processed_expression_parent_verified'
            if k=='markers':data=marker_analysis(rows);write_rows(outdir/'markers.csv',data);r['metrics']={'markers':data,'significant':sum(x['significant'] for x in data)}
            elif k=='sensitivity':data=sensitivity(rows);write_rows(outdir/'sensitivity.csv',data);r['metrics']={'thresholds':data}
            else:
                mapping,h=annotation(annotations,'hgnc');r['hgnc']=h;count=sum(g in mapping for g in rows);r['metrics']['mapped']=count;r['metrics']['tested']=len(rows)
                if k=='mapping':require(count>=.8*len(rows),'HGNC mapping below 80%');r['metrics']['fraction']=count/len(rows)
                elif k=='panel':
                    data=panels(rows,mapping,task['genes']);write_rows(outdir/'panel.csv',data);r['metrics'].update({'genes':data,'measured':sum(x['status']=='measured' for x in data),'fdr_lt_05':sum(x['fdr'] is not None and x['fdr']<.05 for x in data)}); require(r['metrics']['measured']>=.8*len(data),'panel coverage below 80%')
                else:
                    sets,g=annotation(annotations,'reactome');r['reactome']=g
                    if k=='ora':data,m=ora(rows,mapping,sets,effect_threshold=task['effect']);r['metrics'].update(m);r['metrics']['effect_threshold']=task['effect']
                    else:data=ranked(rows,mapping,sets)
                    write_rows(outdir/'pathways.csv',data);r['metrics'].update({'tests':len(data),'fdr_lt_05':sum(x['fdr']<.05 for x in data),'top':data[:8]})
            r['evidence_tier']='exploratory_same_cohort';r['limitations']='Mixed breast-cancer subtypes; bulk composition, treatment and site effects unresolved. Pathway statistics ignore gene correlation; each sensitivity analysis has its own FDR. Not independent validation, cell abundance, spatial interaction, or clinical prediction.'
        elif k=='paper':r['metrics']=paper_data(task['pmcid']);r['evidence_tier']='public_data_availability'
        elif k=='bioproject':r['metrics']=bioproject(task['accession']);r['evidence_tier']='public_project_metadata'
        elif k=='tmt':r['metrics']=tmt_qc();r['evidence_tier']='processed_proteomics_structural_qc'
        elif k=='bulk':r['metrics']=bulk(task,outdir);r['evidence_tier']='exploratory_processed_expression'
        r['status']='completed'
    except (Blocked,OSError,TimeoutError) as e:r['reason']=str(e)[:220]
    except Exception as e:r['status']='failed';r['reason']=type(e).__name__+': '+str(e)[:180]
    (outdir/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({'id':r['id'],'status':r['status'],'evidence_tier':r['evidence_tier'],'reason':r.get('reason')}));return r

def collect(tasks,indir,outdir):
    found=defaultdict(list)
    for p in indir.rglob('result.json'):
        try:r=json.loads(p.read_text());found[r['id']].append(r)
        except Exception:continue
    results=[]
    for t in tasks:
        x=found.get(t['id'],[]);ok=len(x)==1 and x[0].get('task_sha256')==digest(json.dumps(t,sort_keys=True,separators=(',',':')).encode()) and x[0].get('status') in {'completed','blocked','failed'}
        results.append(x[0] if ok else {'id':t['id'],'kind':t['kind'],'status':'missing_or_invalid','evidence_tier':'none','reason':'missing, duplicate or stale artifact'})
    summary={'registered':len(tasks),'status_counts':dict(Counter(r['status'] for r in results)),'evidence_tiers':dict(Counter(r['evidence_tier'] for r in results)),'results':results,'review_ids':[r['id'] for r in results if r['status']!='completed']}
    outdir.mkdir(parents=True,exist_ok=True);(outdir/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n'); lines=['# Research follow-up batch',f'Registered: {len(tasks)}; {summary["status_counts"]}','| Task | Status | Evidence |','|---|---|---|']+[f'| {r["id"]} | {r["status"]} | {r["evidence_tier"]} |' for r in results];(outdir/'summary.md').write_text('\n'.join(lines)+'\n');return summary

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True);sub.add_parser('plan');a=sub.add_parser('prepare');a.add_argument('--out',type=Path,required=True);a=sub.add_parser('run');a.add_argument('--id',required=True);a.add_argument('--parent',type=Path,default=Path('parent'));a.add_argument('--annotations',type=Path,default=Path('annotations'));a.add_argument('--out',type=Path,required=True);a=sub.add_parser('collect');a.add_argument('--input',type=Path,required=True);a.add_argument('--out',type=Path,required=True);a=p.parse_args();tasks=registry()
    if a.cmd=='plan': print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in tasks]},separators=(',',':')))
    elif a.cmd=='prepare': prepare(a.out)
    elif a.cmd=='run': return 1 if run({t['id']:t for t in tasks}[a.id],a.parent,a.annotations,a.out)['status']=='failed' else 0
    else:
        r=collect(tasks,a.input,a.out);print(json.dumps(r['status_counts']));return 1 if r['status_counts'].get('failed') or r['status_counts'].get('missing_or_invalid') else 0
    return 0
if __name__=='__main__':raise SystemExit(main())
