"""Independent exact-grid and paired execution validation. No research promotion."""
import argparse,json,pathlib
import numpy as np
import pandas as pd
from execution_batch import HORIZONS,MODELS,ENTRIES,EXITS,NOTIONALS,COSTS,YEARS,POLICY,dump,sha
from source_checks import TICKERS,PROBES

def run(inp,intraday,out):
    out.mkdir(parents=True,exist_ok=True)
    s=pd.read_csv(inp/"summary.csv")
    a=pd.read_csv(inp/"annual.csv")
    e=pd.read_csv(inp/"ambiguity.csv")
    receipt=json.loads((inp/"execution_receipt.json").read_text())
    source=json.loads((inp/"daily_source_receipt.json").read_text())
    expected={f"{m}_h{h}__{entry}__{exit_rule}__n{n}__c{c}" for m in MODELS for h in HORIZONS for entry in ENTRIES for exit_rule in EXITS for n in NOTIONALS for c in COSTS}
    assert len(s)==3402 and set(s.id)==expected and s.id.is_unique
    assert len(a)==34020 and set(a.id)==expected and not a.duplicated(["id","year"]).any()
    assert a.groupby("id").year.apply(lambda x:set(x)==set(YEARS)).all()
    assert len(e)==1458 and not e.duplicated(["model","horizon","entry","barrier","notional","cost_bp"]).any()
    assert set(e.barrier)=={"fixed","vol15","vol20"}
    assert receipt["cases"]==3402 and receipt["groups"]==18 and receipt["ambiguity_cells"]==1458
    assert receipt["annual_rows"]==len(a) and len(receipt["coverage"])==18
    assert source["input_manifest_sha256"]==receipt["input_manifest_sha256"]
    assert source["audited"]==26 and source["issuer_certified"]==0
    assert source["batch03_reference_manifest_sha256"]=="c2de25522af907836544954cb3cd92eaef8e5239cc6f11d4a395794e0b92ffd8"
    idx=s.set_index("id").sort_index()
    assert (a.groupby("id").n.sum().sort_index()==idx.n).all()
    weighted=(a.n*a.mean_net_intended).groupby(a.id).sum().sort_index()/idx.n
    assert np.allclose(weighted,idx.mean_net_intended,atol=1e-10)
    assert np.allclose(s.mean_gross_intended-s.mean_cost_intended,s.mean_net_intended,atol=1e-10)
    assert s.average_fill_fraction.between(0,1+1e-10).all()
    assert s.win.between(0,1).all() and (s.n>0).all()
    assert (s.ambiguous_intents<=s.n).all() and (e.different_paths<=e.n).all()
    assert (e.mean_envelope_width>=-1e-10).all() and (e.max_envelope_width>=e.mean_envelope_width-1e-10).all()
    assert (s.stop_fraction+s.target_fraction<=1+1e-10).all()
    assert (s.scientific_status=="HOLD").all()
    assert s.groupby(["model","horizon"]).n.nunique().eq(1).all()
    for r in receipt["coverage"]:
        assert sum(x["intents"] for x in r["symbols"])==r["intents"] and not any(x["unresolved"] for x in r["symbols"])
        assert s.loc[(s.model==r["model"])&(s.horizon==r["horizon"]),"n"].eq(r["intents"]).all()
    cost=s.pivot(index=["model","horizon","entry","exit","notional"],columns="cost_bp",values="mean_net_intended")
    assert ((cost[20]>=cost[40]-1e-10)&(cost[40]>=cost[80]-1e-10)).all()
    base=s[(s.entry=="next_open")&(s["exit"]=="time")]
    assert np.allclose(base.paired_delta_open_time,0,atol=1e-12)
    assert len(base)==162
    intr=[]
    for symbol in TICKERS:
        p=intraday/f"intraday-{symbol}"/"intraday_receipt.json"
        r=json.loads(p.read_text())
        assert r["symbol"]==symbol and {x["interval"] for x in r["rows"]}==set(PROBES) and len(r["rows"])==3
        assert r["ten_year_qualified"]==0 and r["quotes_verified"]==0
        intr.extend(r["rows"])
    grouped=s.groupby(["entry","exit","horizon","cost_bp"]).agg(cases=("id","size"),median_net_intended=("mean_net_intended","median"),median_paired_delta=("paired_delta_open_time","median"),median_es05=("es05","median"),median_fill=("average_fill_fraction","median"),positive_cases=("mean_net_intended",lambda x:int((x>0).sum()))).reset_index()
    grouped.to_csv(out/"method_summary.csv",index=False)
    e.to_csv(out/"ambiguity_summary.csv",index=False)
    report={**POLICY,"state":"EXPLORATORY_COMPLETE_SCIENTIFIC_HOLD","execution_cases":len(s),"annual_rows":len(a),"ambiguity_cells":len(e),"matched_intent_groups":receipt["groups"],"positive_mean_cases":int((s.mean_net_intended>0).sum()),"positive_paired_delta_cases":int((s.paired_delta_open_time>1e-10).sum()),"same_intent_support_verified":True,"cost_monotonicity_verified":True,"annual_reconciliation_verified":True,"daily_source_symbols":source["audited"],"issuer_certified":0,"same_file_hash_as_batch03":source["same_file_hash_count"],"intraday_probes":len(intr),"intraday_format_pass":sum(r["state"]=="RECENT_BAR_FORMAT_PASS" for r in intr),"intraday_ten_year_qualified":0,"verified_actual_fills":0,"input_manifest_sha256":receipt["input_manifest_sha256"],"summary_sha256":sha(inp/"summary.csv"),"raw_paths_published":False}
    dump(out/"intraday_summary.json",intr)
    dump(out/"final_receipt.json",report)
    print("BATCH04_VALIDATED",len(s),len(a),len(e),flush=True)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--input",type=pathlib.Path,required=True);p.add_argument("--intraday",type=pathlib.Path,required=True);p.add_argument("--out",type=pathlib.Path,required=True);a=p.parse_args();run(a.input,a.intraday,a.out)
