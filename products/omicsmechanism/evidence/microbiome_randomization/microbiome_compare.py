import csv,json,hashlib
from pathlib import Path
def load(p):return {r['case']:r for r in csv.DictReader(open(p,encoding='utf-8',newline=''))}
a,b=load('microbiome_python.csv'),load('microbiome_r.csv')
assert len(a)==len(b)==108 and set(a)==set(b)
errors={k:0.0 for k in ('r2','p','disp','disp_p')}
mismatch=0; rows=[]
for k,p in a.items():
    q=b[k]
    for f in ('allocations','extreme','disp_extreme'):
        mismatch+=p[f]!=q[f]
    for f in errors:
        if p[f] or q[f]:
            assert p[f] and q[f]
            errors[f]=max(errors[f],abs(float(p[f])-float(q[f])))
    rows.append(dict(case=k,**{'py_'+f:p[f] for f in p if f!='case'},**{'r_'+f:q[f] for f in q if f!='case'}))
with open('microbiome_comparison.csv','w',encoding='utf-8',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
files=['microbiome_randomization.py','test_microbiome_randomization.py','microbiome_audit.py','microbiome_oracle.R','microbiome_compare.py','microbiome_fixtures.csv','microbiome_python.csv','microbiome_r.csv','microbiome_comparison.csv']
s=dict(cases=len(a),dispersion_cases=sum(bool(p['disp_p']) for p in a.values()),count_mismatches=mismatch,max_absolute_error=errors,sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files})
Path('microbiome_summary.json').write_text(json.dumps(s,indent=2)+'\n',encoding='utf-8')
print(json.dumps(s));assert mismatch==0 and max(errors.values())<=1e-10
