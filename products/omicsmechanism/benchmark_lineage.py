"""Synthetic-only benchmark lineage screening; no external acquisition or authorization.
Canonical IDs must come from a separately reviewed identity ledger, not inferred here.
"""
import hashlib
import json
import re
from collections import defaultdict

KEYS={'case_id','domain','study_group','sample_ids','control_sample_ids','run_ids','unit_ids','control_pool_ids','prior_overlap','training_overlap','selection_overlap','rights','assignment','metadata_complete'}
ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z')

def need(ok,msg):
    if not ok: raise ValueError(msg)

def ident(x): return type(x) is str and ID.fullmatch(x) is not None

def id_list(x):
    need(type(x) is list and 1<=len(x)<=10000 and all(ident(v) for v in x) and len(set(x))==len(x),'invalid lineage IDs')
    return set(x)

def screen(calibration,holdout):
    """Audit declared canonical IDs across splits; never certify identity or rights."""
    need(type(calibration) is list and type(holdout) is list and calibration and holdout and len(calibration)+len(holdout)<=1000,'invalid split')
    seen=set(); all_groups=[]; hold=[]
    for rows in (calibration,holdout):
        group=defaultdict(set)
        for row in rows:
            need(type(row) is dict and set(row)==KEYS,'case schema')
            need(ident(row['case_id']) and row['case_id'] not in seen,'duplicate/invalid case ID');seen.add(row['case_id'])
            need(ident(row['study_group']) and row['domain'] in ('bulk','single_cell_pseudobulk'),'study/domain')
            group['study_group'].add(row['study_group'])
            samples=id_list(row['sample_ids']); controls=id_list(row['control_sample_ids'])
            need(controls<=samples,'control samples must be listed in case samples')
            group['samples'] |= samples | controls
            for field in ('run_ids','unit_ids','control_pool_ids'):group[field] |= id_list(row[field])
            for key in ('prior_overlap','training_overlap','selection_overlap'):
                need(row[key] in ('clear','overlap','unknown'),'invalid overlap status')
                if row[key]!='clear':hold.append((row['case_id'],key,row[key]))
            need(row['rights'] in ('reviewed','unknown','restricted'),'invalid rights status')
            need(row['assignment'] in ('reviewed','unknown','unsupported'),'invalid assignment status')
            need(type(row['metadata_complete']) is bool,'invalid metadata flag')
            for key in ('rights','assignment'):
                if row[key]!='reviewed':hold.append((row['case_id'],key,row[key]))
            if not row['metadata_complete']:hold.append((row['case_id'],'metadata_complete','false'))
        all_groups.append(group)
    overlaps={key:sorted(all_groups[0][key]&all_groups[1][key]) for key in sorted(all_groups[0]) if all_groups[0][key]&all_groups[1][key]}
    # Control pools have their own namespace, while control specimens are sample IDs.
    # Identifiers cannot prove disjointness when alias resolution is missing.
    payload={'calibration':calibration,'holdout':holdout}
    return {'status':'STRUCTURAL_HOLD' if overlaps or hold else 'DECLARED_LINEAGE_DISJOINT_ONLY','overlaps':overlaps,'unresolved':hold,'cases':len(seen),'manifest_sha256':hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest(),'external_acquisition_authorized':False,'scientific_validation_authorized':False}

def null_bounds(rows):
    """Study-level any-positive bounds with unknown results retained.
    Distinct study groups are not automatically independent; no CI or pass threshold.
    This estimand differs from contrast-level FWER.
    """
    need(type(rows) is list and rows and len(rows)<=10000,'invalid null rows')
    groups=defaultdict(list); seen=set()
    for r in rows:
        need(type(r) is dict and set(r)=={'study_group','contrast','any_significant'},'null schema')
        need(ident(r['study_group']) and ident(r['contrast']),'null IDs')
        key=(r['study_group'],r['contrast']);need(key not in seen,'duplicate null contrast');seen.add(key)
        need(r['any_significant'] is None or type(r['any_significant']) is bool,'null flag')
        groups[key[0]].append(r['any_significant'])
    positive=sum(any(x is True for x in v) for v in groups.values())
    unknown=sum(not any(x is True for x in v) and any(x is None for x in v) for v in groups.values())
    n=len(groups); contrast_positive=sum(r['any_significant'] is True for r in rows); missing=sum(r['any_significant'] is None for r in rows)
    return {'study_groups':n,'known_positive_groups':positive,'unknown_groups':unknown,'study_any_positive_bounds':[positive/n,(positive+unknown)/n],'contrasts':len(rows),'missing_contrasts':missing,'contrast_any_positive_bounds':[contrast_positive/len(rows),(contrast_positive+missing)/len(rows)],'status':'DESCRIPTIVE_ONLY','scientific_validation_authorized':False}
