"""Research validation collection only; no orders, OOS, or real-data scoring."""
import argparse, datetime as dt, hashlib, json, os, tempfile
from pathlib import Path
import download_hour as provider
import kalman_eurusd_session_engine_v1 as engine
ROOT=Path(__file__).resolve().parent
UTC=dt.timezone.utc
PROVIDER_BLOB='fcda438e033c1c57605b933f944c549220df9e03'
PLAN_SHA='2c4d3c709276933adb3503ad81c7b8b8986c59ba4594cf323dd4c25a9a60cfe7'
ENGINE_SHA='fe1dcdd94df335e4d581e64f1604c6cdaa5f308ed45dda919f616c815851b113'
def sha(b): return hashlib.sha256(b).hexdigest()
def pins():
    f=engine.verify_pins(); b=(ROOT/'download_hour.py').read_bytes()
    if hashlib.sha1(f'blob {len(b)}\0'.encode()+b).hexdigest()!=PROVIDER_BLOB: raise ValueError('PROVIDER_PIN')
    for name,digest in [('kalman_eurusd_session_acquisition_plan.json',PLAN_SHA),('kalman_eurusd_session_engine_v1.py',ENGINE_SHA)]:
        if sha((ROOT/name).read_bytes())!=digest: raise ValueError('PIN_MISMATCH '+name)
    return f

def authorize(date,split,now):
    f=pins()
    if split!='validation': raise ValueError('OOS_LOCKED')
    if date not in f['prospective_plan']['dates']['validation']: raise ValueError('DATE_OUTSIDE_PLAN')
    if now.tzinfo is None: raise ValueError('NAIVE_CLOCK')
    start=dt.datetime.fromisoformat(date+'T05:00:00+00:00')
    if now<start+dt.timedelta(hours=11): raise ValueError('SESSION_NOT_COMPLETE')
    return start

def url(hour):
    return f'https://datafeed.dukascopy.com/datafeed/EURUSD/{hour.year:04d}/{hour.month-1:02d}/{hour.day:02d}/{hour.hour:02d}h_ticks.bi5'

def decode(raw,hour,start):
    rows=[((dt.datetime.fromisoformat(t)-start).total_seconds(),b,a) for t,b,a in provider.decode(raw,hour,'EURUSD')]
    # Full hour QC before commit; no timestamp deduplication or imputation.
    h0=(hour-start).total_seconds(); prev=h0; mins=set()
    for t,b,a in rows:
        if not h0<=t<h0+3600 or (mins and t<=prev): raise ValueError('HOUR_TIMESTAMP')
        if t-prev>120: raise ValueError('HOUR_GAP')
        mins.add(int((t-h0)//60));prev=t
    if len(mins)!=60 or h0+3600-prev>120: raise ValueError('HOUR_COVERAGE')
    return rows

def atomic_new(path,data):
    # Atomic no-replace publication on same filesystem.
    fd,name=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data);f.flush();os.fsync(f.fileno())
        os.link(name,path)
    finally: os.unlink(name)

def collect(date,split,root,now,fetch,mode):
    start=authorize(date,split,now)  # before directory creation or provider call
    if mode not in ('SYNTHETIC','PROVIDER_VALIDATION'): raise ValueError('MODE')
    root=Path(root)/mode/date;root.mkdir(parents=True,exist_ok=True)
    records=[]; allrows=[]
    for i in range(11):
        hour=start+dt.timedelta(hours=i); stem=hour.strftime('%H'); p=root/(stem+'.bi5'); m=root/(stem+'.json'); source=url(hour)
        rec={'hour':hour.isoformat(),'source':source,'role':'warmup' if i<2 else 'score'}
        try:
            if p.exists() or m.exists():
                if not (p.is_file() and m.is_file()): raise ValueError('PARTIAL_PUBLICATION_HOLD')
                raw=p.read_bytes(); old=json.loads(m.read_text());rows=decode(raw,hour,start)
                if old!={**rec,'mode':mode,'sha256':sha(raw),'bytes':len(raw),'quotes':len(rows)}: raise ValueError('ARCHIVE_MISMATCH')
                state='REUSED'
            else:
                raw=fetch(source);rows=decode(raw,hour,start)
                meta={**rec,'mode':mode,'sha256':sha(raw),'bytes':len(raw),'quotes':len(rows)}
                atomic_new(p,raw);atomic_new(m,(json.dumps(meta,sort_keys=True)+'\n').encode());state='ACQUIRED'
            allrows.extend(rows);records.append({**rec,'state':state,'sha256':sha(raw),'quotes':len(rows)})
        except Exception as exc:
            records.append({**rec,'state':'HOLD','reason':type(exc).__name__+': '+str(exc)[:200]})
    result={'mode':mode,'date':date,'freeze_sha256':engine.FREEZE_SHA,'provider_blob':PROVIDER_BLOB,'hours':records,'status':'SESSION_HOLD','qc':None,'scoring':'LOCKED'}
    if all(r['state']!='HOLD' for r in records):
        try:
            result['qc']=engine.qc(allrows);result['status']='SESSION_QC_PASS_UNCERTIFIED'
        except ValueError as exc: result['reason']=str(exc)
    # Only fixture data can be scored here. Provider data stays collection/QC only.
    if mode=='SYNTHETIC' and result['qc']:
        replay=engine.replay(allrows);result['synthetic_replay']={k:replay.get(k) for k in ('status','decisions','metrics')}
    data=(json.dumps(result,indent=2,allow_nan=False)+'\n').encode(); path=root/('attempt-'+sha(data)+'.json')
    if not path.exists(): atomic_new(path,data)
    return result

def main():
    p=argparse.ArgumentParser();p.add_argument('--date',required=True);p.add_argument('--root',type=Path,required=True);p.add_argument('--collect-validation',action='store_true',required=True);a=p.parse_args()
    r=collect(a.date,'validation',a.root,dt.datetime.now(UTC),provider.fetch_raw,'PROVIDER_VALIDATION')
    print(json.dumps(r,indent=2));return 0 if r['status']=='SESSION_QC_PASS_UNCERTIFIED' else 1
if __name__=='__main__': raise SystemExit(main())
