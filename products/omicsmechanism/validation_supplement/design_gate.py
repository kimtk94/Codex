"""Synthetic structural gate prototype. Never authorizes scientific inference."""
from collections import defaultdict
from math import comb, prod, fsum, isfinite

def gate(samples, design, family, correction, basis):
    if type(samples) is not list or not 4<=len(samples)<=64: raise ValueError('sample count')
    if design not in ('paired','independent','blocked') or correction not in ('BH','BY','Holm'): raise ValueError('design or method')
    if type(family) is not list or not 1<=len(family)<=1000 or any(type(x) is not str or not x.strip() or x.strip()!=x for x in family) or len(set(family))!=len(family): raise ValueError('family')
    if basis not in ('unverified','synthetic_randomized','synthetic_symmetric_pairs'): raise ValueError('basis')
    if basis=='synthetic_symmetric_pairs' and design!='paired': raise ValueError('symmetry scope')
    ids=set(); strata=defaultdict(list); units=defaultdict(list)
    for s in samples:
        required={'id','unit','group','guide'}|({'block'} if design=='blocked' else set())
        if type(s) is not dict or set(s)!=required or any(type(v) is not str or not v or v.strip()!=v for v in s.values()) or s['group'] not in ('C','T'): raise ValueError('sample schema')
        if s['id'] in ids: raise ValueError('duplicate sample')
        ids.add(s['id']); units[s['unit']].append(s)
    for u, ss in units.items():
        if design=='paired':
            if len(ss)!=2 or {s['group'] for s in ss}!={'C','T'}: raise ValueError('aggregate guides per unit and condition first; require complete pairs')
            strata[u]=['C','T']
        else:
            if len(ss)!=1: raise ValueError('repeated experimental unit; aggregate or specify supported design')
            strata[ss[0].get('block','all')].append(ss[0]['group'])
    if len(units)<2 or any(set(v)!={'C','T'} for v in strata.values()) or (design=='blocked' and len(strata)<2): raise ValueError('confounded or incomplete strata')
    if sum(s['group']=='C' for s in samples)<2 or sum(s['group']=='T' for s in samples)<2: raise ValueError('insufficient groups')
    a=prod(comb(len(v),v.count('T')) for v in strata.values()); symmetric=all(v.count('T')*2==len(v) for v in strata.values()); floor=(2 if symmetric else 1)/a
    m=len(family); c=fsum(1/i for i in range(1,m+1)) if correction=='BY' else 1
    # Bound for at least one rejection if ALL tests at the floor vs only one at floor and remainder 1.
    possible=floor<=.05/c if correction!='Holm' else floor*m<=.05
    isolated=floor*m*c<=.05
    reasons=['SYNTHETIC_ONLY','NO_VERIFIED_EXTERNAL_ASSIGNMENT_OR_PROVENANCE']
    if basis=='unverified': reasons.append('UNVERIFIED_EXCHANGEABILITY')
    if not possible: reasons.append('FAMILY_RESOLUTION_INSUFFICIENT')
    return dict(status='STRUCTURAL_PASS_ONLY',units=len(units),allocations=a,p_lower_bound=floor,any_rejection_possible=possible,isolated_minimum_rejection_possible=isolated,correction=correction,scientific_significance_authorized=False,reasons=reasons)
