import csv,json,hashlib
from pathlib import Path
def load(p):return {(r['case'],r['host'],r['microbe']):r for r in csv.DictReader(open(p,encoding='utf-8',newline=''))}
a,b=load('matched_python.csv'),load('matched_r.csv')
assert len(a)==len(b)==540 and set(a)==set(b)
errors={'pearson':0.,'partial':0.}; missing=0; rows=[]
for k,p in a.items():
    q=b[k]
    row=dict(case=k[0],host=k[1],microbe=k[2])
    for f in errors:
        assert bool(p[f])==bool(q[f])
        if p[f]:errors[f]=max(errors[f],abs(float(p[f])-float(q[f])))
        else:missing+=1
        row['py_'+f]=p[f];row['r_'+f]=q[f]
    rows.append(row)
with open('matched_comparison.csv','w',encoding='utf-8',newline='') as f:
    w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
files=['matched_matrix.py','test_matched_matrix.py','matched_audit.py','matched_oracle.R','matched_compare.py','matched_fixtures.csv','matched_python.csv','matched_r.csv','matched_comparison.csv']
s=dict(cases=90,rows=len(a),undefined_fields=missing,max_absolute_error=errors,sha256={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in files})
Path('matched_summary.json').write_text(json.dumps(s,indent=2)+'\n',encoding='utf-8')
print(json.dumps(s));assert max(errors.values())<=1e-10
