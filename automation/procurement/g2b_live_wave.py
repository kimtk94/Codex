"""Bounded live collection wave; each shard has an independent database and hard API cap."""
import argparse,datetime as dt,json,subprocess,sys,unittest
from pathlib import Path
from g2b_coverage import BASELINE,EXTENDED
SHARDS={
    "hist01":("service","2025-11-03","2025-11-09",BASELINE,20),
    "hist02":("service","2025-11-10","2025-11-16",BASELINE,20),
    "ext01":("service","2026-12-01","2026-12-07",EXTENDED[:6],10),
    "ext02":("service","2026-12-01","2026-12-07",EXTENDED[6:12],10),
    "ext03":("service","2026-12-01","2026-12-07",EXTENDED[12:18],10),
    "ext04":("service","2026-12-01","2026-12-07",EXTENDED[18:],10),
    "goods01":("goods","2026-11-24","2026-11-30",BASELINE[:7],10),
    "goods02":("goods","2026-11-24","2026-11-30",BASELINE[7:],10),
}
CAP=100
def validate():
    jobs=set()
    for kind,start,end,terms,cap in SHARDS.values():
        a,b=map(dt.date.fromisoformat,(start,end))
        if not 0<=(b-a).days<=6 or len(terms)>cap:raise ValueError("invalid shard")
        for term in terms:
            k=(kind,start,end,term)
            if k in jobs:raise ValueError("overlapping query")
            jobs.add(k)
    if sum(s[4] for s in SHARDS.values())>CAP:raise ValueError("wave budget exceeded")
    return {"shards":len(SHARDS),"queries":len(jobs),"call_limit":sum(s[4] for s in SHARDS.values())}
class Tests(unittest.TestCase):
    def test_caps(self):self.assertEqual(validate(),{"shards":8,"queries":65,"call_limit":100})
    def test_keyword_coverage(self):
        self.assertEqual(tuple(x for k in ("ext01","ext02","ext03","ext04") for x in SHARDS[k][3]),EXTENDED)
    def test_distinct_history(self):self.assertNotEqual(SHARDS["hist01"][1],SHARDS["hist02"][1])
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
