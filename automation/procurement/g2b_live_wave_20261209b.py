"""December 9 second wave; requires verified prior-run request accounting before fan-out."""
import argparse,datetime as dt,json,subprocess,sys,unittest
from pathlib import Path
from g2b_coverage import BASELINE,EXTENDED
SHARDS={
 "hist-mar1":("service","2025-03-01","2025-03-14",BASELINE,35),
 "hist-mar2":("service","2025-03-15","2025-03-31",BASELINE,50),
 "hist-apr1":("service","2025-04-01","2025-04-14",BASELINE,35),
 "hist-apr2":("service","2025-04-15","2025-04-30",BASELINE,50),
 "hist-may1":("service","2025-05-01","2025-05-14",BASELINE,35),
 "hist-may2":("service","2025-05-15","2025-05-31",BASELINE,50),
 "ext-01":("service","2026-10-25","2026-10-31",EXTENDED[:6],8),
 "ext-02":("service","2026-10-25","2026-10-31",EXTENDED[6:12],8),
 "ext-03":("service","2026-10-25","2026-10-31",EXTENDED[12:18],8),
 "ext-04":("service","2026-10-25","2026-10-31",EXTENDED[18:],8),
}
CAP=287
def validate():
    occupied=set();queries=0
    for kind,start,end,terms,cap in SHARDS.values():
        a,b=map(dt.date.fromisoformat,(start,end))
        days=(b-a).days+1
        if not 1<=days<=31:raise ValueError("invalid period")
        count=((days+6)//7)*len(terms)
        if count>cap:raise ValueError("insufficient shard budget")
        queries+=count
        for day in range(days):
            for term in terms:
                k=(kind,a+dt.timedelta(days=day),term)
                if k in occupied:raise ValueError("overlapping date and term")
                occupied.add(k)
    limit=sum(x[4] for x in SHARDS.values())
    if limit>CAP:raise ValueError("wave budget exceeded")
    return {"shards":len(SHARDS),"queries":queries,"call_limit":limit}
class Tests(unittest.TestCase):
    def test_caps(self):self.assertEqual(validate(),{"shards":10,"queries":233,"call_limit":287})
    def test_terms(self):
        self.assertEqual(tuple(t for k in ("ext-01","ext-02","ext-03","ext-04") for t in SHARDS[k][3]),EXTENDED)
    def test_history(self):
        self.assertEqual(len([k for k in SHARDS if k.startswith("hist-")]),6)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--self-test",action="store_true");p.add_argument("--shard",choices=SHARDS);p.add_argument("--out",type=Path);p.add_argument("--plan",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    print(json.dumps(validate()),flush=True)
    if a.plan:return 0
    if not a.shard or not a.out:p.error("shard and output required")
    a.out.mkdir(parents=True,exist_ok=True)
    kind,start,end,terms,cap=SHARDS[a.shard]
    args=[sys.executable,str(Path(__file__).with_name("g2b_collector.py")),"--kind",kind,"--start",start,"--end",end,"--max-calls",str(cap),"--db",str(a.out/"notices.sqlite"),"--export",str(a.out/"candidates.csv")]
    for term in terms:args+=["--term",term]
    return subprocess.run(args).returncode
if __name__=="__main__":raise SystemExit(main())
