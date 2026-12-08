"""V8: cohort-level design audits, pinned donor sign tests, external CRC comparisons.
No raw reads, patient-level exports, inferred pairing from sample order, or permission claims.
"""
import argparse,csv,io,json,math,re,sys
from collections import Counter,defaultdict
from pathlib import Path
from scipy.stats import binomtest
from statistics import median,mean
from engine import fetch,require,Blocked,geo_url,parse_soft
from advance import task_hash,gsepath
from matrix_qc import gzread
from followup import digest
from extension import collect
ROOT=Path(__file__).resolve().parent
MB=1024*1024
TYPES={'B cells','Epithelial cells','Mast cells','Myeloids','Stromal cells','T cells'}
TOPICS={'as','renal','depression','mronj','masld','luad','gastric','glioma'}

def registry():
    o=json.loads((ROOT/'broaden_registry.json').read_text());ts=o['tasks'];ids={t['id'] for t in ts}
    require(o['schema_version']==1 and 0<len(ts)<=64 and len(ids)==len(ts) and all(re.fullmatch('[a-z0-9-]{1,64}',i) for i in ids),'registry IDs')
    for t in ts:
        k=t['kind'];require(k in {'cohort','rank','crc_reuse','crc_external'},'task kind')
        if k=='cohort':require(t['topic'] in TOPICS and re.fullmatch(r'GSE\d+',t['accession']) and 0<t['discovery_samples']<=10000,'candidate registry')
        elif k=='rank':require(t['topic'] in TOPICS and set(t['dependencies'])=={x['id'] for x in ts if x['kind']=='cohort' and x['topic']==t['topic']},'rank dependencies')
        elif k=='crc_reuse':require(re.fullmatch('[0-9a-f]{64}',t['prior_sha256']),'prior hash')
        else:require(t['accession']=='GSE144735','external cohort')
    return ts

def write_csv(p,rows):
    require(rows,'empty rows');keys=list(dict.fromkeys(k for r in rows for k in r))
    with p.open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(rows)

def holm(ps):
    require(all(math.isfinite(p) and 0<=p<=1 for p in ps),'invalid p values')
    n=len(ps);out=[0.]*n;v=0.
    for i,j in enumerate(sorted(range(n),key=ps.__getitem__)):
        v=max(v,min(1.,(n-i)*ps[j]));out[j]=v
    return out

def signrow(pos,neg,n):
    require(all(type(x)==int for x in (pos,neg,n)) and pos>=0 and neg>=0 and pos+neg<=n,'invalid sign counts');nz=pos+neg
    return {'positive_pairs':pos,'negative_pairs':neg,'ties':n-nz,'nonzero_pairs':nz,'sign_test_p':float(binomtest(pos,nz,.5).pvalue) if nz else 1.0}

def correct(rows):
    for r,q in zip(rows,holm([x['sign_test_p'] for x in rows])):r['holm_p']=q
    return rows

def reuse(t,root,out):
    p=root/'crc-prior'/'result.json';require(p.is_file(),'V7 CRC result unavailable');raw=p.read_bytes();require(digest(raw)==t['prior_sha256'],'V7 result hash mismatch');r=json.loads(raw);m=r['metrics']
    require(r['id']=='crc-paired-celltype-composition-v7' and r['status']=='completed' and m['accession']=='GSE132465' and m['matched_patients']==10 and m['cells']==63689 and len(m['summary'])==6 and {x['cell_type'] for x in m['summary']}==TYPES,'V7 provenance or family mismatch')
    rows=[]
    for x in m['summary']:
        require(x['paired_patients']==10,'invalid n');rows.append({'cell_type':x['cell_type'],'median_fraction_difference':x['median_fraction_difference'],**signrow(x['positive_pairs'],x['negative_pairs'],10)})
    correct(rows);write_csv(out/'crc_sign_tests.csv',rows)
    return {'accession':'GSE132465','matched_patients':10,'family_size':6,'holm_lt_05':sum(r['holm_p']<.05 for r in rows),'rows':rows,'prior_result_sha256':digest(raw),'note':'Exploratory reanalysis of the same cohort; exact two-sided sign tests conditional on nonzero pairs, Holm across six broad types. Independent patients assumed from reviewed metadata, compositional and dissociation bias remains.'}

def external_parse(raw,titles):
    require(len(titles)==18 and all(re.fullmatch(r'KUL\d{2}-[TBN]',s) for s in titles),'reviewed KUL sample labels absent');patients=sorted({s[:-2] for s in titles});require(len(patients)==6 and titles=={p+'-'+k for p in patients for k in 'TBN'},'incomplete KUL patient triples')
    rd=csv.reader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t');header=next(rd);norm=[re.sub('[^a-z0-9]','',x.lower()) for x in header];require(len(set(norm))==len(norm),'ambiguous annotation columns')
    # Only explicit reviewed sample and broad author cell type columns; never infer from barcode ordering.
    require('sample' in norm and 'celltype' in norm,'KUL annotation schema requires manual review');si=norm.index('sample');ti=norm.index('celltype');ii=norm.index('index') if 'index' in norm else 0;require(ii not in {si,ti},'cell ID column ambiguous')
    counts=Counter();totals=Counter();seen=set()
    for r in rd:
        if not r:continue
        require(len(r)==len(header) and r[ii] and r[ii] not in seen and r[si] in titles and r[ti] in TYPES,'unexpected/duplicate cell or label');seen.add(r[ii]);counts[r[si],r[ti]]+=1;totals[r[si]]+=1;require(len(seen)<=30000,'annotation row limit')
    require(len(seen)==27414 and set(totals)==titles and set(g for s,g in counts)==TYPES,'KUL expected annotation cardinality differs; review required');rows=[]
    for g in sorted(TYPES):
        for region in 'TB':
            diff=[counts[p+'-'+region,g]/totals[p+'-'+region]-counts[p+'-N',g]/totals[p+'-N'] for p in patients];loo=[median(diff[:i]+diff[i+1:]) for i in range(6)];rows.append({'cell_type':g,'contrast':region+'-N','matched_patients':6,'median_fraction_difference':float(median(diff)),'mean_fraction_difference':float(mean(diff)),'leave_one_min':float(min(loo)),'leave_one_max':float(max(loo)),**signrow(sum(d>0 for d in diff),sum(d<0 for d in diff),6)})
    return correct(rows)

def external(t,out):
    a=t['accession'];raw=fetch(geo_url(a,True),16*MB);meta=parse_soft(raw,a);name='GSE144735_processed_KUL3_CRC_10X_annotation.txt.gz';require(meta['sample_count']==18 and name in meta['supplementary_files'] and set(meta['titles'])==set(meta['sample_ids']),'KUL GEO sample/annotation mismatch');b=fetch(gsepath(a)+'suppl/'+name,4*MB);rows=external_parse(gzread(b,32*MB,require),set(meta['titles'].values()));write_csv(out/'external_crc_composition.csv',rows)
    return {'accession':a,'matched_patients':6,'registered_samples':18,'cells':27414,'family_size':12,'holm_lt_05':sum(x['holm_p']<.05 for x in rows),'rows':rows,'metadata_sha256':digest(raw),'annotation_sha256':digest(b),'note':'Distinct Belgian cohort reported in same publication as GSE132465; core and border paired to normal. Not fully independent study replication. Author labels, paired fractions, Holm over 12 tests, limited n.'}

def design_audit(raw,a):
    x=parse_soft(raw,a);text=raw.decode('utf-8','replace');sample=None;fields=defaultdict(set);platform=Counter();organisms=Counter();series=defaultdict(list);samplefiles=Counter();raw_files=0;sample_present=set();explicit_restriction=False
    for line in text.splitlines():
        if line.startswith('^SAMPLE = '):sample=line.split(' = ',1)[1];sample_present.add(sample);continue
        if line.startswith('^'):sample=None
        if ' = ' not in line:continue
        k,v=line.split(' = ',1)
        if k.startswith('!Series_'):series[k].append(v)
        if k in {'!Series_summary','!Series_overall_design','!Series_supplementary_file','!Sample_description','!Sample_data_processing'} and re.search(r'non[- ]?commercial|controlled.access|restricted access|data use agreement',v,re.I):explicit_restriction=True
        if sample:
            if k=='!Sample_characteristics_ch1' and ':' in v:
                key=v.split(':',1)[0].strip().lower();
                if re.fullmatch(r'[a-z0-9 _/-]{1,80}',key):fields[key].add(sample)
            if k=='!Sample_platform_id' and re.fullmatch(r'GPL\d+',v):platform[v]+=1
            if k=='!Sample_organism_ch1' and re.fullmatch(r'[A-Za-z .-]{2,80}',v):organisms[v]+=1
            if k=='!Sample_supplementary_file' and v.upper()!='NONE':
                fn=v.rsplit('/',1)[-1].lower();samplefiles[fn.rsplit('.',1)[-1]]+=1
    require(sample_present==set(x['sample_ids']) and set(x['titles'])==set(x['sample_ids']),'full sample metadata coverage incomplete')
    fs=x['supplementary_files'];processed=[];other=0
    for f in fs:
        if re.search(r'(count|expression|matrix|annotation|processed|normalized|normalised|abundance|tpm|fpkm|umi|feature|rpkm)',f,re.I) and re.search(r'\.(txt|tsv|csv|xlsx|mtx|h5|h5ad|rds)(\.gz)?$',f,re.I):processed.append(f[:180])
        else:other+=1
    n=x['sample_count'];condition_keys={k:len(v) for k,v in fields.items() if re.search(r'condition|group|tissue|disease|treatment|phenotype|diet|status|region|diagnosis',k)};donor_keys={k:len(v) for k,v in fields.items() if re.search(r'patient|donor|subject|animal|individual|replicate',k)}
    return {'accession':a,'registered_samples':n,'title':' '.join(series.get('!Series_title',[]))[:300],'assay_types':series.get('!Series_type',[]),'organism_counts':dict(organisms),'platform_counts':dict(platform),'sample_metadata_coverage':len(sample_present),'condition_key_coverage':condition_keys,'donor_key_coverage':donor_keys,'series_supplementary_count':len(fs),'processed_filename_candidates':processed[:30],'other_series_files':other,'sample_file_extension_counts':dict(samplefiles),'pubmed_ids':x['pubmed_ids'],'explicit_restriction_detected':explicit_restriction,'quantitative_access_authorized':False,'sha256':digest(raw),'note':'Metadata readiness only. Key coverage is not verified group assignment or donor independence; file names do not establish content, assay equivalence, or permission.'}

def cohort(t):
    a=t['accession'];m=design_audit(fetch(geo_url(a,True),32*MB),a);m['topic']=t['topic'];m['discovery_samples']=t['discovery_samples'];m['sample_count_matches_discovery']=m['registered_samples']==t['discovery_samples'];return m,'completed' if m['sample_count_matches_discovery'] else 'partial'

def rank(t,root,out):
    specs={x['id']:x for x in registry()};rows=[];missing=[]
    for id in t['dependencies']:
        p=root/'cohort'/('v8-result-'+id)/'result.json'
        if not p.is_file():missing.append(id);continue
        r=json.loads(p.read_text());s=specs[id];m=r.get('metrics',{})
        if r.get('task_sha256')!=task_hash(s) or r.get('id')!=id or r.get('status') not in {'completed','partial'} or m.get('accession')!=s['accession']:missing.append(id);continue
        n=m['registered_samples'];cond=max(m['condition_key_coverage'].values(),default=0);donor=max(m['donor_key_coverage'].values(),default=0);files=len(m['processed_filename_candidates']);flag=m['explicit_restriction_detected'];score=0 if flag else int(cond==n)*2+int(donor==n)*2+int(files>0)*2+int(bool(m['pubmed_ids']));rows.append({'accession':s['accession'],'registered_samples':n,'condition_key_max_coverage':cond,'donor_key_max_coverage':donor,'processed_file_candidates':files,'publication_linked':bool(m['pubmed_ids']),'restriction_flag':flag,'metadata_readiness_score':score,'quantitative_access_authorized':False})
    require(rows,'no verified upstream candidate records');rows.sort(key=lambda r:(-r['metadata_readiness_score'],r['accession']));write_csv(out/'candidate_readiness.csv',rows);return {'topic':t['topic'],'expected_candidates':len(t['dependencies']),'verified_candidates':len(rows),'missing':missing,'rows':rows,'note':'Operational metadata-readiness ordering only, not study quality or clinical evidence; all quantitative access still requires review.'},'partial' if missing else 'completed'

TIERS={'cohort':'cohort_design_metadata','rank':'candidate_metadata_triage','crc_reuse':'paired_donor_sign_reanalysis','crc_external':'paired_donor_composition_external'}
def run(t,root,out):
    out.mkdir(parents=True,exist_ok=True);k=t['kind'];r={'id':t['id'],'kind':k,'task_sha256':task_hash(t),'status':'blocked','evidence_tier':'none','metrics':{}}
    try:
        status='completed'
        if k=='cohort':m,status=cohort(t)
        elif k=='rank':m,status=rank(t,root,out)
        elif k=='crc_reuse':m=reuse(t,root,out)
        else:m=external(t,out)
        r.update(status=status,evidence_tier=TIERS[k],metrics=m)
    except Blocked as e:r['reason']='Blocked: '+str(e)[:200]
    except (TimeoutError,OSError) as e:r['reason']='I/O: '+type(e).__name__
    except Exception as e:r.update(status='failed',reason=type(e).__name__+': '+str(e)[:150])
    (out/'result.json').write_text(json.dumps(r,indent=2,allow_nan=False)+'\n');print(json.dumps({k:r.get(k) for k in ('id','status','evidence_tier','reason')}));return r

def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);q=s.add_parser('plan');q.add_argument('--group',choices=['cohort','rank','crc'],required=True);q=s.add_parser('run');q.add_argument('--id',required=True);q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);q=s.add_parser('collect');q.add_argument('--input',type=Path,required=True);q.add_argument('--out',type=Path,required=True);a=p.parse_args();ts=registry()
    if a.cmd=='plan':print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in ts if (t['kind'].startswith('crc_') if a.group=='crc' else t['kind']==a.group)]},separators=(',',':')));return 0
    if a.cmd=='run':return int(run(next(t for t in ts if t['id']==a.id),a.input,a.out)['status']=='failed')
    c=collect(ts,a.input,a.out);p=a.out/'summary.md';p.write_text(p.read_text().replace('V5 public research batch','V8 public research batch'));return int(c['failed']>0 or c['missing_or_invalid']>0)
if __name__=='__main__':sys.exit(main())
