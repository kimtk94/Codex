import csv, random
from microbiome_reference_da import reference_da
from test_microbiome_reference_da import fixture
rng=random.Random(731613)
inputs=[]; outputs=[]
for design in ('independent','paired','blocked'):
    for mode in ('dyadic','integer'):
        for trial in range(20):
            m,x=fixture(design)
            for i in range(len(x)):
                scale=rng.randrange(1,5)
                x[i]=[scale*2**rng.randrange(2,10) for _ in range(3)]+[0] if mode=='dyadic' else [rng.randrange(1,10000) for _ in range(3)]+[0]
            case=f'{design}_{mode}_{trial}'
            for i,(s,row) in enumerate(zip(m['samples'],x)):
                inputs.append(dict(case=case,design=design,mode=mode,stratum=s['subject'] if design=='paired' else s.get('block','all'),treated=int(s['group']=='A'),ref=row[0],target=row[1],stable=row[2]))
            r=reference_da(m,x)
            outputs.extend(dict(case=case,design=design,mode=mode,allocations=r['allocations'],**v) for v in r['rows'])
def write(p,rows):
    with open(p,'w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
write('reference_da_fixtures.csv',inputs);write('reference_da_python.csv',outputs)
print('PYTHON_ROWS',len(outputs))
