import csv, json, random, hashlib
from pathlib import Path
from microbiome_randomization import clr_randomization
from test_microbiome_randomization import fixture
rng=random.Random(731611)
inputs=[];outputs=[]
for design in ['independent','paired','blocked']:
    for trial in range(12):
        m,x=fixture(design)
        for i,row in enumerate(x):
            x[i]=[rng.randrange(1,30),rng.randrange(1,30),rng.randrange(0,3),0]
        for delta in (.001,.01,.05):
            case=f'{design}_{trial}_{delta}'
            for i,(s,row) in enumerate(zip(m['samples'],x)):
                inputs.append(dict(case=case,design=design,delta=delta,stratum=s['subject'] if design=='paired' else s.get('block','all'),treated=int(s['group']=='A'),x=row[0],y=row[1],z=row[2],absent=0))
            r=clr_randomization(m,x,delta)
            outputs.append(dict(case=case,design=design,delta=delta,allocations=r['allocations'],r2=r['partial_r2'],extreme=r['extreme'],p=r['p_exact'],disp=r['dispersion']['mean_distance_difference'],disp_extreme=r['dispersion']['extreme'],disp_p=r['dispersion']['p_exact']))
def write(p,rows):
    with open(p,'w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
write('microbiome_fixtures.csv',inputs);write('microbiome_python.csv',outputs)
print('PYTHON_CASES',len(outputs))
