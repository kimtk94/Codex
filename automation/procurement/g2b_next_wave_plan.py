"""Prepare a bounded next-day queue from live coverage. Planning only; no API calls."""
import argparse,datetime as dt,json,hashlib,unittest
from pathlib import Path
from collections import Counter
from contextlib import closing
from g2b_coverage import BASELINE,EXTENDED,completed_coverage,manifest,days

def plan(db,through,cap=700,shard_limit=40):
    if not 100<=cap<=800 or not 5<=shard_limit<=60:raise ValueError("invalid bounded plan")
    # 60% historical, 25% extended, 15% goods; reserve 25% extra for pagination/retries.
    targets=(("historical","service",dt.date(2021,1,1),dt.date(2025,12,31),BASELINE,60),
             ("expanded","service",dt.date(2026,1,1),through,EXTENDED,25),
             ("goods","goods",dt.date(2026,1,1),through,BASELINE,15))
    cov=completed_coverage(db,dt.date(2021,1,1),through)
    shards=[];occupied=set();remaining=cap
    for name,kind,start,end,terms,pct in targets:
        max_calls=min(remaining,cap*pct//100)
        # Each shard receives its own retry/page reserve; round down to fit the total.
        max_jobs=max_calls*4//5
        m=manifest(start,end,[kind],terms,cov,max_jobs)
        jobs=m["selected_jobs"]
        selected=0;allocated=0
        for i in range(0,len(jobs),shard_limit):
            chunk=jobs[i:i+shard_limit]
            budget=len(chunk)+max(2,(len(chunk)+3)//4)
            if allocated+budget>max_calls:
                while chunk and len(chunk)+max(2,(len(chunk)+3)//4)>max_calls-allocated:chunk=chunk[:-1]
                if not chunk:break
                budget=len(chunk)+max(2,(len(chunk)+3)//4)
            for j in chunk:
                for day in days(dt.date.fromisoformat(j["start"]),dt.date.fromisoformat(j["end"])):
                    k=(kind,j["term"],day)
                    if k in occupied or day in cov.get((kind,j["term"]),set()):raise ValueError("overlap or already covered")
                    occupied.add(k)
            shards.append({"id":name+"-"+str(i//shard_limit+1).zfill(2),"group":name,"jobs":chunk,"min_requests":len(chunk),"max_calls":budget})
            selected+=len(chunk);allocated+=budget
        remaining-=allocated
    report={"schema":1,"through":str(through),"planned_jobs":sum(x["min_requests"] for x in shards),"call_limit":sum(x["max_calls"] for x in shards),"requested_cap":cap,"shard_count":len(shards),"by_group":dict(Counter(x["group"] for x in shards)),"shards":shards,"planning_only":True,"limitations":"Check actual date, provider limits, other use and latest Drive coverage before dispatch. No API calls have been made. Each shard has independent hard cap."}
    assert report["call_limit"]<=cap
    return report
class Tests(unittest.TestCase):
    def test_plan_cap_and_targets(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            p=plan(Path(d)/"missing.sqlite",dt.date(2026,12,8),700,40)
            self.assertLessEqual(p["call_limit"],700)
            self.assertGreater(p["planned_jobs"],400)
            self.assertEqual(set(p["by_group"]),{"historical","expanded","goods"})
            self.assertTrue(p["planning_only"])
    def test_no_existing_coverage(self):
        from tempfile import TemporaryDirectory
        import sqlite3
        with TemporaryDirectory() as d:
            p=Path(d)/"x.sqlite"
            with closing(sqlite3.connect(p)) as c,c:
                c.execute("create table jobs(id,kind,term,begin_date,end_date,status)")
                c.execute("insert into jobs values(?,?,?,?,?,?)",(json.dumps(["service",BASELINE[0],"2025-12-01","2025-12-31",False]),"service",BASELINE[0],"2025-12-01","2025-12-31","complete"))
            q=plan(p,dt.date(2026,12,8),100,5)
            self.assertTrue(all(not(j["kind"]=="service" and j["term"]==BASELINE[0] and j["end"]>="2025-12-01" and j["start"]<="2025-12-31") for s in q["shards"] for j in s["jobs"]))
    def test_cap_rejection(self):
        with self.assertRaises(ValueError):plan(Path("missing.sqlite"),dt.date(2026,12,8),999)
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--work",type=Path);p.add_argument("--through-date",type=dt.date.fromisoformat);p.add_argument("--cap",type=int,default=700);p.add_argument("--self-test",action="store_true");a=p.parse_args()
    if a.self_test:return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if not a.work or not a.through_date:p.error("verified work and through-date required")
    db=a.work/"data/procurement.sqlite"
    if not db.is_file():raise ValueError("database missing")
    result=plan(db,a.through_date,a.cap)
    out=a.work/"analysis/batch_plan/next_wave.json";out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k!="shards"},ensure_ascii=True));return 0
if __name__=="__main__":raise SystemExit(main())
