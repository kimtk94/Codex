"""Generate deterministic synthetic fixtures and execute the pinned Python product."""
import csv, hashlib, json, math, random, sys
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, str(Path("repo/products/omicsmechanism").resolve()))
from stable_prototypes import exact_family
rng = random.Random(731610)
regs = {"R1":{"G1":1,"G2":-1,"G3":1}, "R2":{"G2":1,"G4":-1}, "R3":{"G1":-1,"G3":1,"G5":-1}}
fields = ["case","design","sample","stratum","treated","G1","G2","G3","G4","G5"]
def writer(path, fields, rows):
    with open(path,"w",encoding="utf-8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator="\n"); w.writeheader(); w.writerows(rows)
if sys.argv[1]=="generate":
    inputs=[]; outputs=[]
    for design in ("independent","paired","blocked"):
        template = {"independent":[(0,8,4)],"paired":[(i,2,1) for i in range(4)],"blocked":[(0,3,1),(1,4,2),(2,5,3)]}[design]
        for trial in range(40):
            case=f"{design}_{trial:02d}"
            specs=[(str(s),j<k) for s,n,k in template for j in range(n)]
            rng.shuffle(specs)
            samples=[]; genes=[f"G{i}" for i in range(1,6)]
            x=[]
            for i in range(5):
                # Binary-exact quarter increments; includes ties, zero contrast, large offset.
                offset=(10**14 if trial%4==0 else 0)*(i+1)
                x.append([offset+(0 if trial%10==0 else rng.randrange(-40,41)/4) for _ in specs])
            for j,(stratum,treat) in enumerate(specs):
                sid=f"s{j}"
                s=dict(id=sid,subject=stratum if design=="paired" else sid,group="A" if treat else "B")
                if design=="blocked":s["block"]=stratum
                samples.append(s)
                inputs.append(dict(case=case,design=design,sample=sid,stratum=stratum,treated=int(treat),**{g:x[i][j] for i,g in enumerate(genes)}))
            meta=dict(data_class="synthetic",species="Homo sapiens",namespace="HGNC_symbol",scale="normalized_log_expression",genes=genes,samples=samples,design=design,assignment="randomized",numerator="A",denominator="B")
            res=exact_family(meta,x,regs)
            assert not res["scientific_significance_authorized"]
            outputs.extend(dict(case=case,design=design,allocations=res["allocations"],**row) for row in res["rows"])
    writer("fixtures.csv",fields,inputs)
    writer("python.csv",["case","design","allocations","regulator","effect","extreme","p","bh","by"],outputs)
    print("PYTHON_CASES",120,"ROWS",len(outputs))
else:
    def load(p):return {(r["case"],r["regulator"]):r for r in csv.DictReader(open(p,encoding="utf-8",newline=""))}
    a,b=load("python.csv"),load("r.csv")
    assert set(a)==set(b) and len(a)==360
    errors={k:0.0 for k in ("effect","p","bh","by")}
    summary=defaultdict(lambda:{"rows":0,"allocation_mismatch":0,"extreme_mismatch":0,"max_abs_error":dict(errors)})
    joined=[]
    for key,p in a.items():
        q=b[key]; d=summary[p["design"]]; d["rows"]+=1
        d["allocation_mismatch"]+=int(p["allocations"]!=q["allocations"])
        d["extreme_mismatch"]+=int(p["extreme"]!=q["extreme"])
        row={k:p[k] for k in ("case","design","regulator","allocations","extreme")}
        row.update(r_extreme=q["extreme"],r_allocations=q["allocations"])
        for k in errors:
            err=abs(float(p[k])-float(q[k]))
            d["max_abs_error"][k]=max(d["max_abs_error"][k],err)
            row["py_"+k]=p[k]; row["r_"+k]=q[k]
        joined.append(row)
    writer("comparison.csv",list(joined[0]),joined)
    hashes={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in ("audit.py","oracle.R","fixtures.csv","python.csv","r.csv","comparison.csv")}
    obj=dict(cases=120,rows=360,seed=731610,summary=dict(summary),sha256=hashes)
    Path("summary.json").write_text(json.dumps(obj,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(obj))
    assert all(not d["allocation_mismatch"] and not d["extreme_mismatch"] and max(d["max_abs_error"].values())<=1e-12 for d in summary.values())
    print("CROSS_LANGUAGE_PASS")
