"""Exercise one exact plan shard using synthetic empty API responses.
No provider credentials, API calls, or operational records are accessed.
"""
import argparse,datetime as dt,json,tempfile,unittest
from pathlib import Path
from g2b_exact_plan_runner import read_plan,collect
from g2b_coverage import completed_coverage,days

class EmptyClient:
    def __init__(self,cap):
        self.calls=0;self.max_calls=cap
    def __call__(self,url,params):
        self.calls+=1
        if self.calls>self.max_calls:raise AssertionError("synthetic budget exceeded")
        return 0,[]

def verify_shard(p,name):
    s=next((x for x in p["shards"] if x["id"]==name),None)
    if not s:raise ValueError("unknown shard")
    expected=set()
    for j in s["jobs"]:
        for day in days(dt.date.fromisoformat(j["start"]),dt.date.fromisoformat(j["end"])):
            expected.add((j["kind"],j["term"],day))
    with tempfile.TemporaryDirectory(prefix="g2b-plan-check-") as tmp:
        d=Path(tmp)
        report=collect(s,d,EmptyClient(s["max_calls"]))
        coverage=completed_coverage(d/"notices.sqlite",dt.date(2021,1,1),dt.date.fromisoformat(p["through"]))
        actual={(k,t,day) for (k,t),dd in coverage.items() for day in dd}
        if actual!=expected:raise AssertionError("coverage differs from the plan")
        if report["requests"]!=len(s["jobs"]) or report["completed_this_run"]!=len(s["jobs"]) or report["remaining_this_plan"] or report["failed"]:raise AssertionError("synthetic execution differs from the plan")
        return {"mode":"synthetic_only","shard":name,"verified_queries":len(s["jobs"]),"date_term_units":len(expected),"real_api_calls":0,"cap":s["max_calls"]}
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--plan-file",type=Path,required=True);a.add_argument("--sha256",required=True);a.add_argument("--shard",required=True)
    x=a.parse_args();print(json.dumps(verify_shard(read_plan(x.plan_file,x.sha256),x.shard)),flush=True)
if __name__=="__main__":main()
