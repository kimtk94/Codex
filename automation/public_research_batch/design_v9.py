"""V9 public-topic design and pinned aggregate/metadata follow-up.
No private researcher mappings, donor rows, raw reads, or quantitative access claims.
"""
import argparse, hashlib, json, math, re, sys, time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from scipy.stats import t, norm, binom, binomtest, chi2
from scipy.special import ndtr, roots_legendre
from functools import lru_cache

ROOT=Path(__file__).resolve().parent
def need(ok,msg):
    if not ok: raise ValueError(msg)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def spec_hash(s):return sha(json.dumps(s,sort_keys=True,separators=(",",":")).encode())
def registry():
    o=json.loads((ROOT/"design_v9_registry.json").read_text(encoding="utf-8"))
    ts=o["tasks"];need(o["schema_version"]==1 and len(ts)==75,"registry count")
    need(len({x["id"] for x in ts})==75,"duplicate IDs")
    need({k:sum(x["kind"]==k for x in ts) for k in ("design","audit","aggregate")}=={"design":30,"audit":40,"aggregate":5},"task counts")
    for s in ts:
        need(re.fullmatch(r"[a-z0-9-]{1,80}",s["id"]),"bad ID")
        if s["kind"]=="design":need(s["design"] in {"paired","independent","carrier","binary"},"design kind")
        else:
            need(re.fullmatch(r"[0-9a-f]{64}",s["prior_sha256"]) and s["prior_status"] in {"completed","partial","blocked"},"prior lineage")
            if s["kind"]=="audit":need(re.fullmatch(r"GSE\d+",s["accession"]) and s["prior_id"].split("-")[1].upper()==s["accession"],"GEO lineage")
    return ts
def min_n(predicate,cap=1000000,lo=2):
    hi=lo
    while not predicate(hi):
        need(hi<cap,"sample bound exceeded")
        hi=min(cap,hi*2)
    while lo<hi:
        mid=(lo+hi)//2
        if predicate(mid):hi=mid
        else:lo=mid+1
    return lo
@lru_cache(maxsize=8)
def quadrature(order):
    x,w=roots_legendre(order)
    return (x+1)/2,w/2
@lru_cache(maxsize=512)
def scaled_chi(df,order):
    u,w=quadrature(order)
    return (chi2.ppf(u,df)/df)**.5,w
@lru_cache(maxsize=4096)
def power_t(n,d,paired,alpha,order=256):
    df=n-1 if paired else 2*n-2
    delta=d*math.sqrt(n if paired else n/2)
    crit=t.ppf(1-alpha/2,df)
    scales,w=scaled_chi(df,order)
    return float(w@(ndtr(-crit*scales-delta)+ndtr(delta-crit*scales)))
def design(s):
    k=s["design"]; rows=[]
    if k=="carrier":
        for p in (.005,.01,.02):
            for target in (10,20):
                n=min_n(lambda n:binom.sf(target-1,n,p)>=.90,lo=target)
                rows.append(dict(assumed_carrier_probability=p,target_carriers=target,probability_target=.90,screened_people=n,screened_with_15pct_unusable=math.ceil(n/.85),achieved_probability=float(binom.sf(target-1,n,p))))
    elif k=="binary":
        for diff in (.10,.20,.30):
            for goal in (.80,.90):
                p0=.20;p1=p0+diff;pm=(p0+p1)/2
                def calc(alpha):
                    n=math.ceil((norm.ppf(1-alpha/2)*math.sqrt(2*pm*(1-pm))+norm.ppf(goal)*math.sqrt(p0*(1-p0)+p1*(1-p1)))**2/diff**2)
                    return int(n)
                n=calc(.05);nadj=calc(.05/6)
                rows.append(dict(baseline_probability=p0,alternative_probability=p1,target_power=goal,alpha=.05,n_per_arm=n,total_independent_patients=2*n,n_per_arm_with_15pct_unusable=math.ceil(n/.85),n_per_arm_bonferroni_6=nadj,method="normal approximation; equal groups"))
    else:
        paired=k=="paired"
        for d in (.3,.5,.8):
            for goal in (.8,.9):
                n=min_n(lambda n:power_t(n,d,paired,.05)>=goal,cap=10000)
                adj=min_n(lambda n:power_t(n,d,paired,.05/6)>=goal,cap=10000)
                rows.append(dict(assumed_standardized_effect=d,target_power=goal,alpha=.05,n_per_arm_or_pairs=n,total_independent_units=n if paired else 2*n,n_per_arm_or_pairs_with_15pct_unusable=math.ceil(n/.85),n_per_arm_or_pairs_bonferroni_6=adj,achieved_power=power_t(n,d,paired,.05),method="numerical noncentral-t power (256-node quadrature); equal groups" if not paired else "paired numerical noncentral-t power; standardized within-pair differences"))
    return dict(endpoint=s["endpoint"],independent_unit_and_requirements=s["unit"],scenario_count=len(rows),rows=rows,assumptions="Hypothetical planning values, not observed effects. 15% unusable-unit allowance; six-endpoint Bonferroni is a sensitivity only. Not a final protocol; survival, interactions, clustering, batch and rare groups need separate model-specific calculations.")
def prior(s,inputs):
    group=s.get("prior_group","v8")
    p=inputs/group/"collected"/(group+"-result-"+s["prior_id"])/"result.json"
    if not p.is_file():raise ValueError("prior result missing")
    raw=p.read_bytes();need(sha(raw)==s["prior_sha256"],"prior hash mismatch")
    j=json.loads(raw);need(j["id"]==s["prior_id"] and j["status"]==s["prior_status"],"prior record mismatch");return j
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):raise ValueError("unexpected redirect")
def get_json(endpoint,params):
    need(endpoint in {"esearch.fcgi","esummary.fcgi"},"endpoint")
    time.sleep(1.1)
    url="https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"+endpoint+"?"+urlencode(params)
    with build_opener(NoRedirect()).open(Request(url,headers={"User-Agent":"PublicResearchBatch/9.0","Accept":"application/json"}),timeout=12) as f:
        raw=f.read(1024*1024+1)
    need(len(raw)<=1024*1024,"metadata byte budget")
    return json.loads(raw),sha(raw)
def retry_geo(a):
    first,h1=get_json("esearch.fcgi",{"db":"gds","term":a+"[ACCN]","retmode":"json","retmax":5})
    ids=first["esearchresult"]["idlist"];need(0<len(ids)<=5 and all(re.fullmatch(r"\d+",i) for i in ids),"accession search returned no bounded IDs")
    second,h2=get_json("esummary.fcgi",{"db":"gds","id":",".join(ids),"retmode":"json"})
    hits=[v for v in second.get("result",{}).values() if isinstance(v,dict) and v.get("accession")==a]
    need(len(hits)==1,"no unique exact accession")
    h=hits[0]
    return dict(accession=a,title=str(h.get("title",""))[:350],taxon=str(h.get("taxon",""))[:100],registered_samples=h.get("n_samples"),search_sha256=h1,summary_sha256=h2,metadata_only=True,quantitative_access_authorized=False,decision="HOLD: verify full design, assay, donor IDs and data rights")
def audit(s,j,network):
    if j["status"]=="blocked":
        if not network:return {"accession":s["accession"],"reason":"alternate metadata lookup pending; local network not attempted","quantitative_access_authorized":False},"blocked"
        return retry_geo(s["accession"]),"partial"
    m=j["metrics"];n=m["registered_samples"]
    need(m["accession"]==s["accession"] and n>0,"metadata mismatch")
    keys=m["donor_key_coverage"]; explicit={k:v for k,v in keys.items() if re.search(r"patient|donor|subject|animal|individual",k,re.I)}
    organism=m["organism_counts"]; human=organism.get("Homo sapiens",0)==n
    reasons=["quantitative reuse and independence require separate review"]
    if not human:reasons.append("nonhuman or mixed organism; not human clinical replication")
    if max(explicit.values(),default=0)<n:reasons.append("explicit donor/animal/subject field coverage incomplete")
    if max(m["condition_key_coverage"].values(),default=0)<n:reasons.append("condition field coverage incomplete")
    if not m["processed_filename_candidates"]:reasons.append("no recognized processed filename")
    if m["explicit_restriction_detected"]:reasons.append("restriction metadata detected")
    if s["topic"] in {"as","mronj"} and not any("protein" in a.lower() for a in m["assay_types"]):reasons.append("transcriptomic or other assay is not direct serum protein validation")
    return dict(accession=s["accession"],topic=s["topic"],title=m["title"],registered_samples=n,organism_counts=organism,assays=m["assay_types"],explicit_donor_field_max=max(explicit.values(),default=0),replicate_field_is_not_donor=True,condition_field_max=max(m["condition_key_coverage"].values(),default=0),processed_candidates=len(m["processed_filename_candidates"]),decision="HOLD",blockers=reasons,quantitative_access_authorized=False,source_sha256=m["sha256"]),"completed"
def aggregate(s,j):
    m=j["metrics"];id=s["prior_id"]
    if id=="crc-primary-exact-sign-family":
        need(m["accession"]=="GSE132465" and len(m["rows"])==6 and m["matched_patients"]==10,"CRC lineage")
        rows=[]
        for x in m["rows"]:
            n=x["nonzero_pairs"];p=x["positive_pairs"];need(n>0 and p+x["negative_pairs"]==n,"sign count")
            a=binomtest(p,n).proportion_ci(.95,method="exact")
            b=binomtest(p,n).proportion_ci(1-.05/6,method="exact")
            rows.append(dict(cell_type=x["cell_type"],n=n,positive_fraction=p/n,pointwise95_low=a.low,pointwise95_high=a.high,bonferroni_family95_low=b.low,bonferroni_family95_high=b.high))
        return dict(accession=m["accession"],rows=rows,note="Exact intervals for positive direction among nonzero paired differences; same cohort, not effect magnitude or clinical replication")
    if "salt" in id:
        rows=m["rows"];measured=[x for x in rows if x["status"]=="descriptive"];stable=[x for x in measured if x["all_leave_one_same_nonzero_sign"]]
        return dict(group=m["group"],libraries=m["libraries"],measured=len(measured),stable_count=len(stable),stable_genes=[{"gene":x["gene"],"median_difference":x["median_difference"],"leave_one_min":x["leave_one_each_min"],"leave_one_max":x["leave_one_each_max"]} for x in stable],note="Library-level direction coverage only; no independent-animal inference")
    rows=m["pairs"];expected=m["expected_libraries"]
    need(expected==m["verified_libraries"],"library coverage incomplete")
    return dict(group=m["group"],verified_libraries=expected,pair_count=len(rows),all_library_pairs=sum(x["n"]==expected for x in rows),zero_evaluable_pairs=sum(x["n"]==0 for x in rows),rows=[dict(a=x["a"],b=x["b"],evaluable_libraries=x["n"],fraction=x["n"]/expected) for x in rows],note="Evaluable coverage, not interaction, spatial proximity or significance")
def run(s,inputs,out,network=False):
    r=dict(id=s["id"],kind=s["kind"],task_sha256=spec_hash(s),status="blocked",metrics={})
    prior_verified=False
    try:
        if s["kind"]=="design":r.update(status="completed",metrics=design(s))
        else:
            j=prior(s,inputs);prior_verified=True
            if s["kind"]=="audit":
                m,status=audit(s,j,network);r.update(status=status,metrics=m)
            else:r.update(status="completed",metrics=aggregate(s,j))
    except Exception as e:
        r["reason"]=str(e)[:180];r["status"]="blocked" if prior_verified and s["kind"]=="audit" and s.get("prior_status")=="blocked" else "failed"
    p=out/s["id"];p.mkdir(parents=True,exist_ok=True);(p/"result.json").write_text(json.dumps(r,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    return r
def plan(ts):
    return {"include":[{"chunk":i//5,"ids":",".join(s["id"] for s in ts[i:i+5]),"group":ts[i]["kind"]} for i in range(0,len(ts),5)]}
def collect(ts,inputs,out):
    by={}
    for p in inputs.rglob("result.json"):
        j=json.loads(p.read_text(encoding="utf-8"));need(j["id"] not in by,"duplicate results");by[j["id"]]=j
    need(set(by)=={s["id"] for s in ts},"missing or unexpected task result")
    for s in ts:need(by[s["id"]]["task_sha256"]==spec_hash(s),"task hash mismatch")
    stats={k:sum(r["status"]==k for r in by.values()) for k in ("completed","partial","blocked","failed")}
    scenarios=sum(r["metrics"].get("scenario_count",0) for r in by.values())
    out.mkdir(parents=True,exist_ok=True);summary={"tasks":len(ts),"scenarios":scenarios,"status":stats,"results":list(by.values())}
    (out/"summary.json").write_text(json.dumps(summary,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    (out/"summary.md").write_text("# V9 public research design\n\n"+str(stats)+"\n\nHypothetical planning scenarios: "+str(scenarios)+"; evidence results are not clinical validation.\n",encoding="utf-8")
    print(json.dumps({"tasks":len(ts),"scenarios":scenarios,"status":stats}));return int(stats["failed"]>0 or scenarios!=180)
def main():
    p=argparse.ArgumentParser();p.add_argument("cmd",choices=["plan","run","collect"]);p.add_argument("--input",type=Path,default=Path("inputs"));p.add_argument("--out",type=Path,default=Path("outputs"));p.add_argument("--ids",default="");p.add_argument("--network",action="store_true");a=p.parse_args();ts=registry()
    if a.cmd=="plan":print(json.dumps(plan(ts),separators=(",",":")));return 0
    if a.cmd=="collect":return collect(ts,a.input,a.out)
    ids=set(a.ids.split(",")) if a.ids else {s["id"] for s in ts};need(ids<={s["id"] for s in ts},"unknown task")
    results=[run(s,a.input,a.out,a.network) for s in ts if s["id"] in ids]
    print(json.dumps({k:sum(r["status"]==k for r in results) for k in ("completed","partial","blocked","failed")}));return int(any(r["status"]=="failed" for r in results))
if __name__=="__main__":sys.exit(main())