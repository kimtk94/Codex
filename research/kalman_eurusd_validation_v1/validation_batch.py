"""Synthetic-only prospective validation batch mechanics. No real-data reader."""
import datetime as dt
import math
import random
import kalman_eurusd_session_engine_v1 as engine
import validation_adapter as adapter

COSTS=("low","mid","high")
def contract(now):
    if now.tzinfo is None: raise ValueError("NAIVE_CLOCK")
    dates=engine.verify_pins()["prospective_plan"]["dates"]["validation"]
    if now<dt.datetime.fromisoformat(dates[-1]+"T16:00:00+00:00"):
        raise ValueError("VALIDATION_WINDOW_OPEN")
    return dates

def decision(days,trades,gp,gl):
    if days<15 or trades<25: return "HOLD_INSUFFICIENT"
    if gp<=gl: return "STOP_NONPOSITIVE"
    return "VALIDATION_CRITERIA_MET_NOT_APPROVED"

def summarize(results,dates,now):
    if dates!=contract(now) or set(results)!=set(dates):
        raise ValueError("DATE_INVENTORY")
    eligible=[]; excluded={}
    for d in dates:
        v=results[d]
        if v is None:
            excluded[d]="MISSING"; continue
        if v["status"] in ("QC_HOLD","EXECUTION_HOLD"):
            excluded[d]=v["status"]; continue
        if v["status"]!="SYNTHETIC_MECHANICS_PASS" or v["decisions"]!=396:
            raise ValueError("SESSION_STATUS")
        if not isinstance(v["trades"],list) or len(v["trades"])>27:
            raise ValueError("TRADES")
        eligible.append((d,v))
    scenarios={}
    for k in COSTS:
        daily=[]; all_trades=[]
        for d,v in eligible:
            x=[t["costs"][k]["net"] for t in v["trades"]]
            if any(not math.isfinite(n) for n in x): raise ValueError("NONFINITE")
            if len(x)!=v["metrics"][k]["trades"] or not math.isclose(sum(x),v["metrics"][k]["net"],abs_tol=1e-8):
                raise ValueError("METRIC_MISMATCH")
            daily.append(sum(x)); all_trades.extend(x)
        gp=sum(x for x in all_trades if x>0)
        gl=-sum(x for x in all_trades if x<0)
        peak=eq=dd=0.
        for x in all_trades:
            eq+=x;peak=max(eq,peak);dd=max(dd,peak-eq)
        # Day bootstrap, eligible dates including zero-trade dates, diagnostic only.
        rng=random.Random(20261202)
        draws=sorted(sum(rng.choices(daily,k=len(daily))) for _ in range(10000)) if daily else []
        scenarios[k]=dict(trades=len(all_trades),net=sum(all_trades),positive=gp,negative=gl,
                          pf=gp/gl if gl else None,pf_state="FINITE" if gl else ("NO_LOSSES" if gp else "UNDEFINED_NO_TRADES"),
                          drawdown_units=dd,max_positive_trade_share=max([0.]+all_trades)/gp if gp else None,
                          bootstrap95=[draws[249],draws[9749]] if draws else None)
    mid=scenarios["mid"]
    return dict(status="SYNTHETIC_BATCH_ONLY",eligible_dates=len(eligible),excluded=excluded,planned_dates=len(dates),
                scenarios=scenarios,diagnostic_decision=decision(len(eligible),mid["trades"],mid["positive"],mid["negative"]),
                oos_authorized=False,real_validation_dates=0,actual_capital_model=False)

def run_fixture(kinds,now):
    dates=contract(now)
    if set(kinds)!=set(dates): raise ValueError("DATE_INVENTORY")
    results={}
    for d in dates:
        kind=kinds[d]
        if kind is None: results[d]=None;continue
        if kind not in ("trend","flat","qc_missing"): raise ValueError("FIXTURE_ONLY")
        rows=engine.fixture("flat" if kind=="qc_missing" else kind)
        if kind=="qc_missing": rows=[r for r in rows if int(r[0]//60)!=20]
        results[d]=engine.replay(rows)
    return summarize(results,dates,now)
