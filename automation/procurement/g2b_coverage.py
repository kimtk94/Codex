"""Audit completed G2B collection coverage and generate a quota-bounded backfill manifest.
Completeness is measured in date x kind x exact search term, not unknown market records.
"""
import argparse
import datetime as dt
import json
import sqlite3
import tempfile
import unittest
from collections import defaultdict
from contextlib import closing
from pathlib import Path

BASELINE = ("유전체","전사체","단백체","단백질체","대사체","단일세포","싱글셀","공간전사체",
            "RNA-seq","WGS","WES","시퀀싱","염기서열","마이크로바이옴")
EXTENDED = ("오믹스","멀티오믹스","다중오믹스","메타게놈","유전자발현","유전자 발현",
            "후성유전체","메틸화","NGS","Olink","LC-MS","질량분석","프로테오믹스",
            "메타볼로믹스","PacBio","Nanopore","롱리드","공간전사","single cell",
            "spatial transcriptomics","RNA sequencing","데이터 생산","정보 생산")

def days(a,b):
    if b<a:
        raise ValueError("end before start")
    return (a+dt.timedelta(days=i) for i in range((b-a).days+1))

def uncovered_windows(a,b,covered):
    first=last=None
    for day in days(a,b):
        if day in covered:
            if first is not None:
                yield first,last
            first=last=None
            continue
        if first is None:
            first=day
        last=day
        if (last-first).days==6:
            yield first,last
            first=last=None
    if first is not None:
        yield first,last

def completed_coverage(db_path, a,b):
    result=defaultdict(set)
    if not db_path.exists():
        return result
    with closing(sqlite3.connect(db_path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        for job,kind,term,start,stop in db.execute("SELECT id,kind,term,begin_date,end_date FROM jobs WHERE status='complete'"):
            identity=json.loads(job)
            if not isinstance(identity,list) or len(identity)!=5 or identity[-1] is not False:
                continue
            begin=max(a,dt.date.fromisoformat(start))
            end=min(b,dt.date.fromisoformat(stop))
            if begin<=end:
                result[(kind,term)].update(days(begin,end))
    return result

def manifest(start,end,kinds,terms,coverage,max_jobs):
    annual=[]
    missing=[]
    expected=(end-start).days+1
    for year in range(start.year,end.year+1):
        a=max(start,dt.date(year,1,1))
        b=min(end,dt.date(year,12,31))
        target=(b-a).days+1
        covered=sum(sum(a<=d<=b for d in coverage.get((k,t),())) for k in kinds for t in terms)
        total=target*len(kinds)*len(terms)
        annual.append({"year":year,"completed_date_term_units":covered,"target_date_term_units":total,
                       "coverage_percent":round(100*covered/total,3)})
    for kind in kinds:
        for term in terms:
            for a,b in uncovered_windows(start,end,coverage.get((kind,term),set())):
                missing.append({"kind":kind,"term":term,"start":str(a),"end":str(b)})
    missing.sort(key=lambda j:(j["end"],j["start"],j["kind"],j["term"]),reverse=True)
    return {"start":str(start),"end":str(end),"kinds":list(kinds),"terms":list(terms),
            "annual_coverage":annual,"target_date_term_units":expected*len(kinds)*len(terms),
            "completed_date_term_units":sum(x["completed_date_term_units"] for x in annual),
            "missing_windows":len(missing),"minimum_remaining_requests":len(missing),
            "selected_jobs":missing[:max_jobs],
            "limitations":"Each missing window needs at least one request; pagination/retries add calls. Use a separate daily request cap. Completed exact-term/date coverage does not imply complete market coverage."}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path)
    p.add_argument("--start",type=dt.date.fromisoformat,default=dt.date(2021,1,1))
    p.add_argument("--end",type=dt.date.fromisoformat)
    p.add_argument("--kind",action="append",choices=("service","goods","foreign","other"))
    p.add_argument("--scope",choices=("baseline","expanded","broad"),default="baseline")
    p.add_argument("--max-jobs",type=int,default=600)
    p.add_argument("--output",type=Path)
    p.add_argument("--self-test",action="store_true")
    a=p.parse_args()
    if a.self_test:
        return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    if a.db is None or a.end is None or a.end<a.start or a.max_jobs<1:
        p.error("require db, valid end and positive max-jobs")
    terms=BASELINE if a.scope=="baseline" else BASELINE+EXTENDED if a.scope=="expanded" else ("",)
    data=manifest(a.start,a.end,a.kind or ("service",),terms,completed_coverage(a.db,a.start,a.end),a.max_jobs)
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        a.output.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in data.items() if k not in ("selected_jobs","terms")},ensure_ascii=True))
    return 0

class Tests(unittest.TestCase):
    def test_gaps_and_7day_windows(self):
        a=dt.date(2024,2,26); b=dt.date(2024,3,9)
        covered={dt.date(2024,2,29)}
        result=list(uncovered_windows(a,b,covered))
        self.assertEqual(result,[(a,dt.date(2024,2,28)),(dt.date(2024,3,1),dt.date(2024,3,7)),(dt.date(2024,3,8),b)])
    def test_union_no_double_count(self):
        a=dt.date(2025,12,30); b=dt.date(2026,1,5)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.sqlite"
            with closing(sqlite3.connect(p)) as db,db:
                db.execute("CREATE TABLE jobs(id,kind,term,begin_date,end_date,status)")
                for start,stop,status,legacy in [("2025-12-30","2026-01-02","complete",False),("2026-01-01","2026-01-03","complete",False),("2026-01-04","2026-01-05","failed",False),("2026-01-04","2026-01-05","complete",True)]:
                    db.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?)",(json.dumps(["service","x",start,stop,legacy]),"service","x",start,stop,status))
            c=completed_coverage(p,a,b)
            self.assertEqual(len(c[("service","x")]),5)
            m=manifest(a,b,["service"],["x"],c,1)
            self.assertEqual(m["completed_date_term_units"],5)
            self.assertEqual(m["missing_windows"],1)
            self.assertEqual(m["annual_coverage"][0]["coverage_percent"],100)
    def test_exact_term_scope(self):
        a=dt.date(2026,1,1)
        m=manifest(a,a,["service","goods"],["x","y"],{("service","x"):{a}},2)
        self.assertEqual(m["missing_windows"],3)
        self.assertEqual(len(m["selected_jobs"]),2)

if __name__=="__main__":
    raise SystemExit(main())
