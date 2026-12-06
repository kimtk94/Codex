"""Reproduce v0.2.0 synthetic audit against pinned public product source."""
import urllib.request,tempfile,pathlib,hashlib,subprocess,sys,json,time,random,math,tracemalloc
head='45f47c28f5509be0484f542ec56ae5a8e7fea886'
base='https://raw.githubusercontent.com/kimtk94/Codex/'+head+'/products/omicsmechanism/'
with tempfile.TemporaryDirectory(prefix='oma_v020_audit_') as d:
 p=pathlib.Path(d)
 for name in ['engine.py','test_engine.py']:
  b=urllib.request.urlopen(base+name,timeout=15).read()
  (p/name).write_bytes(b)
  print('SOURCE',name,hashlib.sha256(b).hexdigest(),flush=True)
 r=subprocess.run([sys.executable,'-m','unittest','-v','test_engine'],cwd=d,capture_output=True,text=True)
 print('UNIT_EXIT',r.returncode,r.stderr,flush=True)
 if r.returncode: sys.exit(r.returncode)
 sys.path.insert(0,d)
 import engine as e
 rng=random.Random(7302); errors=[]; logs=[]
 for _ in range(150):
  N=rng.randint(513,20000); K=rng.randint(1,min(N,500)); n=rng.randint(1,min(N,1000)); k=rng.randint(0,min(K,n))
  lo=max(0,n-(N-K),k); hi=min(K,n)
  num=sum(math.comb(K,x)*math.comb(N-K,n-x) for x in range(lo,hi+1))
  den=math.comb(N,n)
  expected=math.log(num)-math.log(den)
  actual=e.hypergeom_log_tail(N,K,n,k)
  logs.append(abs(expected-actual)); errors.append(abs(math.exp(expected)-math.exp(actual)))
 print('ORACLE',len(logs),max(logs),max(errors),flush=True)
 assert max(logs)<1e-8
 logp=e.hypergeom_log_tail(20000,1000,1000,1000)
 print('EXTREME_LOGP',logp,'LOG10',logp/math.log(10),flush=True)
 N,S=20000,1000
 ids=[f'G{i}' for i in range(N)]
 genes={x:{'padj':0.01 if i<N//20 else 0.9,'log2fc':1 if i%2 else -1} for i,x in enumerate(ids)}
 sets={f'P{j}':set(rng.sample(ids,100)) for j in range(S)}
 start=time.perf_counter(); rows=e.ora(genes,sets); elapsed=time.perf_counter()-start
 result_hash=hashlib.sha256(e.canonical(rows).encode()).hexdigest()
 tracemalloc.start(); start=time.perf_counter(); rows2=e.ora(genes,sets); _,peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
 print('PERF',N,S,len(rows),elapsed,'TRACEMALLOC_PEAK_BYTES',peak,'TRACED_SECONDS',time.perf_counter()-start,'RESULT_SHA256',result_hash,flush=True)
 assert result_hash==hashlib.sha256(e.canonical(rows2).encode()).hexdigest()
 print('AUDIT_DONE',sys.version.split()[0],flush=True)
