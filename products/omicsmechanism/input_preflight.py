"""Offline synthetic-only preflight; not authorization or statistical inference."""
import math
from collections import Counter, defaultdict
from itertools import combinations


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ids(values):
    require(type(values) is list and values and all(type(v) is str and v and v.strip() == v for v in values), 'invalid IDs')
    require(len(set(values)) == len(values), 'duplicate IDs')
    return values


def matrix(rows, columns, counts=False):
    require(type(rows) is list and rows, 'empty matrix')
    for row in rows:
        require(type(row) is list and len(row) == columns, 'matrix width mismatch')
        for x in row:
            if counts:
                require(type(x) is int and 0 <= x <= 2**53-1, 'invalid count')
            else:
                require(type(x) in (int, float) and abs(x) <= 1e100 and math.isfinite(x), 'invalid expression')


def sample_preflight(meta, expression):
    required = {'data_class','species','namespace','scale','genes','samples','design','assignment','numerator','denominator'}
    require(type(meta) is dict and set(meta) == required, 'unsupported metadata or covariates')
    require(meta['data_class'] == 'synthetic' and meta['species'] == 'Homo sapiens', 'synthetic human only')
    require(meta['namespace'] in ('Ensembl_gene','HGNC_symbol') and meta['scale'] == 'normalized_log_expression', 'unsupported namespace or scale')
    genes = ids(meta['genes'])
    samples = meta['samples']
    require(type(samples) is list and samples, 'missing samples')
    design = meta['design']
    require(design in ('independent','paired','blocked'), 'unsupported design')
    require(meta['assignment'] == 'randomized', 'randomized design required; declaration not proof')
    groups = ids([meta['numerator'],meta['denominator']])
    keys = {'id','subject','group'} | ({'block'} if design == 'blocked' else set())
    require(all(type(s) is dict and set(s) == keys for s in samples), 'unsupported sample fields')
    ids([s['id'] for s in samples])
    require(all(type(s['subject']) is str and s['subject'] and s['subject'].strip() == s['subject'] and s['group'] in groups for s in samples), 'invalid subject/group')
    require(len(expression) == len(genes), 'gene count mismatch')
    matrix(expression, len(samples))
    by = defaultdict(list)
    for s in samples:
        key = s['subject'] if design == 'paired' else s.get('block','all')
        require(type(key) is str and key and key.strip() == key, 'invalid block')
        by[key].append(s['group'])
    if design != 'paired':
        ids([s['subject'] for s in samples])
    else:
        require(len(by) >= 2 and all(len(v) == 2 and set(v) == set(groups) for v in by.values()), 'incomplete or duplicate pairs')
    if design == 'blocked':
        require(len(by) >= 2, 'at least two blocks required')
    require(all(set(v) == set(groups) for v in by.values()), 'confounded or empty group within stratum')
    require(min(Counter(s['group'] for s in samples).values()) >= 2, 'insufficient group replicates')
    allocations = math.prod(math.comb(len(v), v.count(groups[0])) for v in by.values())
    return {'status':'STRUCTURAL_PASS_ONLY','design':design,'samples':len(samples),'genes':len(genes),'strata':len(by),'allocations':allocations,'min_attainable_p_lower_bound':1/allocations if allocations.bit_length() < 1024 else None,'scientific_significance_authorized':False}


def microbiome_qc(meta, counts, pseudocount=0.5):
    require(type(meta) is dict and set(meta) == {'data_class','assay','features','samples','feature_level'}, 'unsupported microbiome metadata')
    require(meta['data_class'] == 'synthetic', 'synthetic only')
    require((meta['assay'],meta['feature_level']) in (('16S','ASV'),('shotgun','species')), 'assay/feature mismatch')
    features, samples = ids(meta['features']), ids(meta['samples'])
    require(len(samples) >= 2 and len(counts) == len(samples), 'sample count mismatch')
    require(type(pseudocount) in (int,float) and 0 < pseudocount <= 1e6, 'invalid pseudocount')
    matrix(counts,len(features),counts=True)
    require(all(sum(row)>0 for row in counts), 'zero-depth sample')
    alpha, clr, rel = [], [], []
    for sample,row in zip(samples,counts):
        total=sum(row); p=[x/total for x in row]; rel.append(p)
        logs=[math.log(x+pseudocount) for x in row]; mean=math.fsum(logs)/len(logs)
        clr.append([v-mean for v in logs])
        alpha.append({'sample':sample,'depth':total,'observed':sum(x>0 for x in row),'shannon':-math.fsum(x*math.log(x) for x in p if x)})
    distances=[]
    for i,j in combinations(range(len(samples)),2):
        distances.append({'a':samples[i],'b':samples[j],'bray_curtis_relative':math.fsum(abs(x-y) for x,y in zip(rel[i],rel[j]))/2,'aitchison_pseudocount':math.dist(clr[i],clr[j])})
    return {'status':'SYNTHETIC_DESCRIPTIVE_ONLY','assay':meta['assay'],'alpha':alpha,'distances':distances,'clr':clr,'pseudocount':pseudocount,'all_zero_features':[f for f,col in zip(features,zip(*counts)) if not any(col)],'differential_abundance_authorized':False}
