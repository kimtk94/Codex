import csv,random
from matched_matrix import matched_association
from test_matched_matrix import fixture
rng=random.Random(731612)
inputs=[];outputs=[]
for trial in range(30):
    meta,h,m,c=fixture()
    n=8
    c['names']=['c1','c2']
    c['values']=[[(-1)**i,(-1)**(i//2)] for i in range(n)]
    h['values']=[[3*c['values'][i][0]+rng.randrange(-5,6),rng.randrange(-8,9),5] for i in range(n)]
    m['values']=[[rng.randrange(1,30),rng.randrange(0,15),0] for i in range(n)]
    # Guarantee the second taxon occurs.
    m['values'][0][1]=1
    for delta in (.001,.01,.05):
        case=f'{trial}_{delta}'
        for i in range(n):
            inputs.append(dict(case=case,delta=delta,c1=c['values'][i][0],c2=c['values'][i][1],h1=h['values'][i][0],h2=h['values'][i][1],m1=m['values'][i][0],m2=m['values'][i][1]))
        r=matched_association(meta,h,m,c,delta)
        for row in r['rows']:
            outputs.append(dict(case=case,**row))
def write(p,rows):
    with open(p,'w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
write('matched_fixtures.csv',inputs);write('matched_python.csv',outputs)
print('PYTHON_ROWS',len(outputs))
