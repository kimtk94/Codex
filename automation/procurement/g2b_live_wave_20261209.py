"""December 9 bounded collection wave. A small actual query must succeed before fan-out."""
import argparse,datetime as dt,json,subprocess,sys,unittest
from pathlib import Path
from g2b_coverage import BASELINE,EXTENDED
SHARDS={
 "canary":("service","2025-11-01","2025-11-02",BASELINE[:1],3),
 "hist-nov":("service","2025-11-01","2025-11-02",BASELINE[1:],18),
 "hist-oct":("service","2025-10-01","2025-10-31",BASELINE,85),
 "hist-sep":("service","2025-09-01","2025-09-30",BASELINE,85),
 "hist-aug":("service","2025-08-01","2025-08-31",BASELINE,85),
 "hist-jul":("service","2025-07-01","2025-07-31",BASELINE,85),
 "hist-jun":("service","2025-06-01","2025-06-30",BASELINE,85),
 "ext-01":("service","2026-11-01","2026-11-30",EXTENDED[:6],40),
 "ext-02":("service","2026-11-01","2026-11-30",EXTENDED[6:12],40),
 "ext-03":("service","2026-11-01","2026-11-30",EXTENDED[12:18],40),
 "ext-04":("service","2026-11-01","2026-11-30",EXTENDED[18:],32),
 "goods-01":("goods","2026-11-01","2026-11-23",BASELINE[:7],35),
 "goods-02":("goods","2026-11-01","2026-11-23",BASELINE[7:],35),
 "recent-base":("service","2026-12-08","2026-12-08",BASELINE,25),
 "recent-ext":("service","2026-12-08","2026-12-08",EXTENDED,30),
}
CAP=750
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
    def test_caps(self):self.assertEqual(validate(),{"shards":15,"queries":572,"call_limit":723})
    def test_terms(self):
        self.assertEqual(tuple(t for k in ("ext-01","ext-02","ext-03","ext-04") for t in SHARDS[k][3]),EXTENDED)
    def test_canary(self):
        self.assertEqual(SHARDS["canary"][3]+SHARDS["hist-nov"][3],BASELINE)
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
