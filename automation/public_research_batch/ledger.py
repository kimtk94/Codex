"""Cross-run result ledger: reuse only task-identical, structurally valid results."""
import argparse
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
import engine

VALID={'completed','partial','blocked','failed'}
TIERS={'none','bibliographic_metadata','public_metadata','aggregate_calculation','processed_expression_analysis','processed_matrix_qc'}


def fingerprint(task):
    return hashlib.sha256(json.dumps(task,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def valid(row,task):
    if not isinstance(row,dict) or row.get('id')!=task['id'] or row.get('kind')!=task['kind'] or row.get('source')!=task['source'] or row.get('task_sha256')!=fingerprint(task): return False
    if row.get('status') not in VALID or row.get('evidence_tier') not in TIERS or not isinstance(row.get('metrics'),dict): return False
    cp=row.get('checkpoints'); keys={f'CP{i:02}' for i in engine.CHECKPOINTS}
    if not isinstance(cp,dict) or set(cp)!=keys or not all(isinstance(x,dict) and x.get('status') in engine.STATUS and isinstance(x.get('detail'),str) for x in cp.values()): return False
    statuses={x['status'] for x in cp.values()}
    if row['status']=='completed' and (statuses & {'blocked','failed'} or 'passed' not in statuses or row['evidence_tier']=='none'): return False
    if row['status'] in {'partial','blocked','failed'} and not statuses & {'blocked','failed'}: return False
    return True


def read_summary(path):
    p=Path(path); raw=p.read_bytes(); engine.require(len(raw)<=32*1024*1024,'summary byte limit exceeded')
    doc=json.loads(raw); rows=doc.get('results'); engine.require(isinstance(rows,list),'summary lacks results')
    seen=set(); out={}
    for r in rows:
        engine.require(isinstance(r,dict) and isinstance(r.get('id'),str) and r['id'] not in seen,'duplicate or invalid result ID in summary')
        seen.add(r['id']); out[r['id']]=r
    return out,hashlib.sha256(raw).hexdigest()


def retry_class(row,task):
    if not valid(row,task): return 'new_missing_or_changed'
    if row['status']=='completed': return 'completed'
    reasons=[x['detail'].lower() for x in row['checkpoints'].values() if x['status'] in {'blocked','failed'}]
    if reasons and all('network unavailable' in x or 'http 429' in x or 'http 503' in x for x in reasons): return 'transient_network'
    return 'manual_review'


def select(tasks,prior,ids=None):
    index={t['id']:t for t in tasks}
    if ids:
        engine.require(len(ids)==len(set(ids)) and set(ids)<=set(index),'duplicate or unknown requested task IDs')
        return [index[i] for i in ids]
    return [t for t in tasks if retry_class(prior.get(t['id']),t) in {'new_missing_or_changed','transient_network'}]


def merge(tasks,previous,current,outdir,previous_run_id='',current_run_id='',previous_hash='',current_hash='',head_sha='',attempt=''):
    """Current attempted rows supersede prior rows, even if missing/invalid. Unattempted prior rows are reused only if valid."""
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True); provenance={}; invalid=[]
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        for t in tasks:
            tid=t['id']; is_current=tid in current; r=current.get(tid) if is_current else previous.get(tid)
            if not valid(r,t):
                if r is not None: invalid.append(tid)
                provenance[tid]={'origin':'missing_or_invalid','attempted_current':is_current}
                continue
            p=root/tid;p.mkdir(); (p/'result.json').write_text(json.dumps(r,allow_nan=False),encoding='utf-8')
            if is_current:
                provenance[tid]={'origin':'current','run_id':current_run_id,'head_sha':head_sha,'attempt':attempt}
            else:
                # Preserve original origin in a previously merged ledger, if present.
                old=r.get('ledger_provenance',{}); actual=old.get('run_id',previous_run_id) if isinstance(old,dict) else previous_run_id
                provenance[tid]={'origin':'reused','run_id':actual,'imported_from_run_id':previous_run_id}
        summary=engine.summarize(tasks,root,outdir)
    summary['ledger_schema_version']=1
    summary['ledger_inputs']={'previous_run_id':previous_run_id,'previous_sha256':previous_hash,'current_run_id':current_run_id,'current_sha256':current_hash,'current_head_sha':head_sha,'current_attempt':attempt}
    summary['reuse_counts']=dict(Counter(x['origin'] for x in provenance.values())); summary['invalid_or_stale_ids']=invalid
    classes={t['id']:retry_class(r,t) for t,r in zip(tasks,summary['results'])}; summary['retry_classes']=classes
    summary['automatic_retry_task_ids']=[k for k,v in classes.items() if v in {'new_missing_or_changed','transient_network'}]; summary['manual_review_ids']=[k for k,v in classes.items() if v=='manual_review']
    for r in summary['results']: r['ledger_provenance']=provenance[r['id']]
    (outdir/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    (outdir/'retry_ids.txt').write_text(','.join(summary['retry_task_ids'])+'\n',encoding='utf-8')
    (outdir/'automatic_retry_ids.txt').write_text(','.join(summary['automatic_retry_task_ids'])+'\n',encoding='utf-8')
    (outdir/'manual_review_ids.txt').write_text(','.join(summary['manual_review_ids'])+'\n',encoding='utf-8')
    with (outdir/'summary.md').open('a',encoding='utf-8') as f:
        f.write(f'\n## Cross-run ledger\nReused / current / missing: {summary["reuse_counts"]}\nPrior run: {previous_run_id or "none"}; current: {current_run_id or "local"}.\nAutomatic retry: {summary["automatic_retry_task_ids"]}\nManual review: {summary["manual_review_ids"]}\nTask-identical adapter results only; review source and analysis version before scientific use.\n')
    return summary


def main():
    p=argparse.ArgumentParser(); p.add_argument('--registry',default=str(engine.ROOT/'registry.json')); sub=p.add_subparsers(dest='cmd',required=True)
    for cmd in ('plan','merge'):
        a=sub.add_parser(cmd);a.add_argument('--previous',type=Path);a.add_argument('--out',type=Path,required=True)
        if cmd=='plan': a.add_argument('--ids',default='');a.add_argument('--limit',type=int,default=64)
        else: a.add_argument('--current',type=Path,required=True);a.add_argument('--previous-run-id',default='')
    a=p.parse_args(); tasks=engine.load_registry(a.registry); prior,ph=read_summary(a.previous) if a.previous else ({},'')
    if a.cmd=='plan':
        requested=[x.strip() for x in a.ids.split(',') if x.strip()];engine.require(1<=a.limit<=64 and (not requested or len(requested)<=a.limit),'batch limit exceeded');pending=select(tasks,prior,requested);chosen=pending[:a.limit];a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(chosen),encoding='utf-8');a.out.with_name('deferred_ids.json').write_text(json.dumps([t['id'] for t in pending[a.limit:]])+'\n',encoding='utf-8');print(json.dumps({'include':[{'id':t['id'],'kind':t['kind']} for t in chosen]},separators=(',',':')))
    else:
        current,ch=read_summary(a.current);engine.require(not a.previous_run_id or re.fullmatch(r'[0-9]+',a.previous_run_id),'invalid previous run ID');result=merge(tasks,prior,current,a.out,a.previous_run_id,os.environ.get('GITHUB_RUN_ID',''),ph,ch,os.environ.get('GITHUB_SHA',''),os.environ.get('GITHUB_RUN_ATTEMPT',''));print(json.dumps({'status_counts':result['status_counts'],'reuse_counts':result['reuse_counts'],'retry':result['retry_task_ids']}))

if __name__=='__main__': main()
