"""Synthetic, fixed-reference log-ratio contrasts; not absolute abundance inference."""
import math
from input_preflight import ids, matrix, require
from stable_prototypes import exact_family


def reference_da(meta, counts):
    """A priori tested taxa vs one positive reference taxon; exact randomization.

    No pseudocount, feature selection, or reference selection is performed.
    A zero in a tested or reference feature rejects the entire family.
    Internally the signed-score numerical engine is reused with artificial
    coordinate IDs; those IDs are not gene annotations or biological mappings.
    """
    required={'data_class','assay','feature_level','features','samples','design',
              'assignment','numerator','denominator','reference','tested_features'}
    require(type(meta) is dict and set(meta)==required,'metadata schema')
    require(meta['data_class']=='synthetic','synthetic only')
    require((meta['assay'],meta['feature_level']) in (('16S','ASV'),('shotgun','species')),'assay mismatch')
    features=meta['features']; samples=meta['samples']
    require(type(features) is list and 2<=len(features)<=1000,'feature cap')
    require(type(samples) is list and 4<=len(samples)<=24,'sample cap')
    ids(features)
    tested=meta['tested_features']
    require(type(tested) is list and 1<=len(tested)<=32,'family cap')
    ids(tested)
    ref=meta['reference']
    require(type(ref) is str and ref in features and ref not in tested,'invalid fixed reference')
    index={f:i for i,f in enumerate(features)}
    require(all(f in index for f in tested),'unknown tested feature')
    require(type(counts) is list and len(counts)==len(samples),'count sample mismatch')
    matrix(counts,len(features),counts=True)
    ri=index[ref]
    require(all(row[ri]>0 and all(row[index[f]]>0 for f in tested) for row in counts),
            'zero in fixed reference/test family; no automatic replacement')
    coordinates=['C'+str(i) for i in range(len(tested))]
    x=[[math.log2(row[index[f]]/row[ri]) for row in counts] for f in tested]
    internal=dict(data_class='synthetic',species='Homo sapiens',namespace='HGNC_symbol',
                  scale='normalized_log_expression',genes=coordinates,samples=samples,
                  design=meta['design'],assignment=meta['assignment'],
                  numerator=meta['numerator'],denominator=meta['denominator'])
    # These metadata fields satisfy the existing synthetic numeric engine only.
    # No microbiome taxon is represented as a real human gene.
    numerical=exact_family(internal,x,{c:{c:1} for c in coordinates})
    rows={r['regulator']:r for r in numerical['rows']}
    out=[]
    for f,c in zip(tested,coordinates):
        r=rows[c]
        out.append(dict(feature=f,reference=ref,effect_log2_ratio=r['effect'],
                        ratio_of_geometric_ratios=2**r['effect'],extreme=r['extreme'],
                        p_exact=r['p'],bh=r['bh'],by=r['by']))
    return dict(status='SYNTHETIC_RELATIVE_ONLY',design=meta['design'],
                reference=ref,allocations=numerical['allocations'],tested_features=tested[:],
                untested_features=[f for f in features if f!=ref and f not in tested],
                rows=out,absolute_abundance_inference_authorized=False,
                scientific_significance_authorized=False,reference_stability_validated=False)
