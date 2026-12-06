import csv,json,hashlib
from pathlib import Path
def load(p):return {(r['case'],r['feature']):r for r in csv.DictReader(open(p,encoding='utf-8',newline=''))}
a,b=load('reference_da_python.csv'),load('reference_da_r.csv')
assert len(a)==len(b)==240 and set(a)==set(b)
errors={k:0.0 for k in ('effect_log2_ratio','p_exact','bh','by')}
mismatch=0; rows=[]
for k,p in a.items():
    q=b[k]; mismatch+=sum(p[f]!=q[f] for f in ('allocations','extreme'))
    row=dict(case=k[0],feature=k[1],design=p['design'],mode=p['mode'],py_extreme=p['extreme'],r_extreme=q['extreme'],allocations=p['allocations'])
    for f in errors:
        errors[f]=max(errors[f],abs(float(p[f])-float(q[f])))
        row['py_'+f]=p[f];row['r_'+f]=q[f]
    rows.append(row)
with open('reference_da_comparison.csv','w',encoding='utf-8',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
files=['microbiome_reference_da.py','test_microbiome_reference_da.py','reference_da_audit.py','reference_da_oracle.R','reference_da_compare.py','reference_da_fixtures.csv','reference_da_python.csv','reference_da_r.csv','reference_da_comparison.csv']
s=dict(cases=120,rows=240,count_mismatches=mismatch,max_absolute_error=errors,sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files})
Path('reference_da_summary.json').write_text(json.dumps(s,indent=2)+'\n',encoding='utf-8')
print(json.dumps(s));assert mismatch==0 and max(errors.values())<=1e-10
