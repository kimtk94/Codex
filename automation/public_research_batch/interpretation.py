"""Read-only downstream checks on reviewed GSE184869 aggregate gene statistics.
No patient-level values, no claims of replication or spatial/cell-type localization.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlparse
from scipy.stats import t as student_t, hypergeom

from engine import bh, require, Blocked

HGNC_URL='https://storage.googleapis.com/public-download-files/hgnc/tsv/tsv/hgnc_complete_set.txt'
REACTOME_URL='https://reactome.org/download/current/ReactomePathways.gmt.zip'
PARENT_MATRIX_SHA='1519f2400cc0e2e82a18599d7c6711745d48aa0107941baff5c9314c64d70f95'
PARENT_STATS_SHA='0a07686abd9f8dcb3d95a3eebf3ac380cf3bc3029457e85f5e6c368ae168d5f0'
MARKERS={
 'CD3D':('ENSG00000167286','https://www.ncbi.nlm.nih.gov/gene/915'),
 'CD8A':('ENSG00000153563','https://www.ncbi.nlm.nih.gov/gene/925'),
 'CD163':('ENSG00000177575','https://www.ncbi.nlm.nih.gov/gene/9332'),
 'CXCL13':('ENSG00000156234','https://grch37.ensembl.org/Homo_sapiens/Gene/Summary?g=ENSG00000156234'),
 'EPCAM':('ENSG00000119888','https://grch37.ensembl.org/Homo_sapiens/Gene/Summary?g=ENSG00000119888'),
 'MKI67':('ENSG00000148773','https://grch37.ensembl.org/Homo_sapiens/Gene/Summary?g=ENSG00000148773'),
}

class FixedSources(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        # Reject redirects to any other resource; only two published datasets allowed.
        require(newurl in {HGNC_URL,REACTOME_URL},'unexpected annotation redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch_fixed(url,limit):
    require(url in {HGNC_URL,REACTOME_URL},'unapproved annotation source')
    with build_opener(FixedSources()).open(Request(url,headers={'User-Agent':'PublicResearchBatch/3.0'}),timeout=35) as r:
        require(r.geturl() in {HGNC_URL,REACTOME_URL},'unexpected annotation response URL')
        raw=r.read(limit+1)
    require(0<len(raw)<=limit,'annotation source byte budget exceeded'); return raw

def load_parent(root):
    root=Path(root); res=json.loads((root/'result.json').read_text()); m=res['metrics']
    require(res['id']=='gse184869-paired' and res['evidence_tier']=='processed_expression_analysis' and m['sha256']==PARENT_MATRIX_SHA and m['matched_pairs']==45,'parent source mismatch')
    require(all(res['checkpoints'][f'CP{i:02}']['status']=='passed' for i in (1,2,3,4,5,6,8,11)),'parent evidence gates incomplete')
    raw=(root/'gene_statistics.csv').read_bytes(); require(len(raw)<=8*1024*1024,'aggregate table exceeds budget')
    require(hashlib.sha256(raw).hexdigest()==PARENT_STATS_SHA,'reviewed parent statistics hash mismatch')
    rows={}
    for r in csv.DictReader(io.StringIO(raw.decode('utf-8'))):
        gid=r['gene_id']; require(re.fullmatch(r'ENSG\d{11}',gid) and gid not in rows,'invalid or duplicate Ensembl gene ID')
        delta,dz,p,q=map(float,(r['mean_paired_log2_difference_M_minus_P'],r['paired_dz'],r['p_value'],r['bh_fdr']))
        require(all(map(math.isfinite,(delta,dz,p,q))) and 0<=p<=1 and 0<=q<=1 and int(r['pairs'])==45 and (delta==0 and dz==0 or delta*dz>0),'invalid paired statistics')
        expected_p=2*student_t.sf(abs(dz)*math.sqrt(45),44)
        require(math.isclose(p,expected_p,rel_tol=1e-6,abs_tol=1e-15),'parent t-statistic consistency mismatch')
        rows[gid]={'gene_id':gid,'mean_difference':delta,'dz':dz,'p':p,'fdr':q,'pairs':45}
    require(len(rows)==m['tested_genes']==16714,'parent gene count mismatch')
    qs=bh([r['p'] for r in rows.values()]); require(all(math.isclose(q,r['fdr'],rel_tol=1e-7,abs_tol=1e-12) for q,r in zip(qs,rows.values())),'parent BH mismatch')
    require(sum(r['fdr']<.05 for r in rows.values())==m['bh_fdr_lt_0_05'],'parent significance count mismatch')
    return rows,hashlib.sha256(raw).hexdigest()

def marker_analysis(rows):
    out=[]
    for symbol,(gid,source) in MARKERS.items():
        require(gid in rows,'reviewed marker missing in parent: '+symbol)
        r=rows[gid]; delta,dz=r['mean_difference'],r['dz']; half=abs(delta/dz)/math.sqrt(45)*student_t.ppf(.975,44) if dz else None
        out.append({'symbol':symbol,'mapping_source':source,**r,'ci95_low':delta-half if half is not None else None,'ci95_high':delta+half if half is not None else None,'significant':r['fdr']<.05})
    return out

def hgnc_mapping(raw):
    src=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')),delimiter='\t'); require({'symbol','ensembl_gene_id','status'}<=set(src.fieldnames or []),'HGNC format mismatch')
    ids=defaultdict(set); symbols=defaultdict(set)
    for r in src:
        gid=r['ensembl_gene_id']; symbol=r['symbol']
        if r['status']=='Approved' and re.fullmatch(r'ENSG\d{11}',gid or '') and symbol:
            ids[gid].add(symbol); symbols[symbol].add(gid)
    result={k:next(iter(v)) for k,v in ids.items() if len(v)==1 and len(symbols[next(iter(v))])==1}
    require(len(result)>10000,'HGNC mapping unexpectedly small')
    return result

def parse_reactome(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names=[x for x in z.infolist() if x.filename.endswith('.gmt') and not x.is_dir()]
        require(len(names)==1 and names[0].file_size<=64*1024*1024,'Reactome GMT archive format/budget mismatch')
        content=z.read(names[0]).decode('utf-8')
    sets={}
    for line in content.splitlines():
        if not line: continue
        fields=line.split('\t'); require(len(fields)>=3,'invalid GMT row')
        name,pid,*genes=fields
        match=re.search(r'R-([A-Z]{3})-(\d+)(?:$|[/?#])',pid)
        require(match,'unexpected Reactome pathway identifier')
        if match[1]!='HSA': continue
        pid='R-HSA-'+match[2]; require(pid not in sets,'duplicate human Reactome pathway')
        sets[pid]=(name,set(genes))
    require(len(sets)>100,'Reactome pathway inventory unexpectedly small'); return sets

def ora(rows,mapping,sets,min_size=10,max_size=500,effect_threshold=.5):
    # Fixed, explicitly exploratory directional ORA; universe = all uniquely mapped measured genes.
    universe={mapping[g] for g in rows if g in mapping}; require(len(universe)==sum(g in mapping for g in rows),'nonunique measured mapping')
    require(len(universe)>=.8*len(rows),'annotation coverage below 80%')
    targets={d:{mapping[g] for g,r in rows.items() if g in mapping and r['fdr']<.05 and r['mean_difference']*sign>=effect_threshold} for d,sign in [('higher_in_metastasis',1),('lower_in_metastasis',-1)]}
    out=[]
    for pid,(name,genes) in sorted(sets.items()):
        genes=genes&universe
        if not min_size<=len(genes)<=max_size: continue
        for direction,target in targets.items():
            overlap=genes&target; p=float(hypergeom.sf(len(overlap)-1,len(universe),len(genes),len(target)))
            require(math.isfinite(p) and 0<=p<=1,'invalid enrichment probability')
            out.append({'pathway_id':pid,'pathway_name':name,'direction':direction,'universe_size':len(universe),'pathway_size':len(genes),'target_size':len(target),'overlap':len(overlap),'p':p,'overlap_symbols':';'.join(sorted(overlap))})
    require(out,'no eligible pathways')
    for r,q in zip(out,bh([r['p'] for r in out])): r['fdr']=q
    return sorted(out,key=lambda x:(x['fdr'],x['p'],x['pathway_id'],x['direction'])),{'mapped_genes':len(universe),'tested_genes':len(rows),'target_sizes':{k:len(v) for k,v in targets.items()},'directional_tests':len(out)}

def write_rows(path,rows):
    require(rows,'empty output');
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--parent',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--mode',choices=['markers','pathways'],required=True);p.add_argument('--source-run-id',required=True); a=p.parse_args(); require(re.fullmatch(r'\d+',a.source_run_id),'invalid run ID');a.out.mkdir(parents=True,exist_ok=True)
    summary={'mode':a.mode,'source_run_id':a.source_run_id,'status':'blocked','parent_matrix_sha256':PARENT_MATRIX_SHA,'evidence_tier':'none'}
    try:
        rows,sha=load_parent(a.parent); summary['parent_gene_statistics_sha256']=sha
        if a.mode=='markers':
            out=marker_analysis(rows); write_rows(a.out/'markers.csv',out);summary.update({'status':'completed','evidence_tier':'exploratory_processed_expression','markers':out,'significant_markers':sum(r['significant'] for r in out),'higher_fdr_05':sum(r['fdr']<.05 and r['mean_difference']>0 for r in rows.values()),'lower_fdr_05':sum(r['fdr']<.05 and r['mean_difference']<0 for r in rows.values())})
        else:
            h=fetch_fixed(HGNC_URL,24*1024*1024);g=fetch_fixed(REACTOME_URL,8*1024*1024); mapping=hgnc_mapping(h); sets=parse_reactome(g)
            out,metrics=ora(rows,mapping,sets);write_rows(a.out/'pathways.csv',out);summary.update({'status':'completed','evidence_tier':'exploratory_pathway_overlap','source_urls':[HGNC_URL,REACTOME_URL],'source_sha256':[hashlib.sha256(x).hexdigest() for x in (h,g)],'metrics':metrics,'fdr_05_pathways':sum(r['fdr']<.05 for r in out),'top_pathways':out[:12]})
    except (Blocked,OSError,TimeoutError) as e: summary['reason']=str(e)[:220]
    summary['limitations']='Same public mixed-subtype cohort; no independent replication, treatment-adjusted or TNBC-specific inference. ORA is descriptive and does not account for gene correlation or overlapping pathways. Unadjusted marker CIs are pointwise, not simultaneous.'
    (a.out/'result.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n');print(json.dumps({k:v for k,v in summary.items() if k not in ('markers','top_pathways')}))
    return 0

if __name__=='__main__': raise SystemExit(main())
