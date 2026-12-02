"""Exploratory frozen Bear timing versus stock selection; no live or prospective data."""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kalman_outcome_attribution"))
from artifact_cash_replay import verified_directory, EXPECTED, ARTIFACTS, RUN_ID
from outcome_profile import load_original, KEY, ASOF, normalize_keys
from regime_cash_replay import CORE, HIGH_RISK, candidates, old_tables, audit_original

ETFS = ("SPY", "QQQ", "SMH")


def market_days(prices, sessions, portfolio):
    state = portfolio.market_state(prices)
    # Preserve the original provider-row lag convention, including missing VIX.
    eligible = state.bull.eq(False) & state.vix_prior.gt(0) & state.vix_prior.le(45)
    return [d for d in sessions[:-4] if bool(eligible.get(d, False))]


def date_events(days, sessions, state, portfolio):
    index = {d: i for i, d in enumerate(sessions)}
    out = []
    for d in sorted(set(days)):
        i = index[d]
        if i + 4 >= len(sessions):
            raise ValueError("UNMATURED_EVENT")
        trend, vol, lead = portfolio.classify_state(state.loc[d])
        out.append(dict(symbol="LOT_" + str(d.date()), signal_date=d,
                        entry_date=sessions[i+1], exit_date=sessions[i+4],
                        priority=0.0, signal_regime=trend,
                        signal_volatility=vol, signal_tech_leadership=lead))
    return out


def simulate(events, prices, sessions, portfolio, cohort, cap, cost, etf=None):
    # Original simulator holds by symbol. Here the source signal (or date lot)
    # is the position key; ETF prices substitute only the traded instrument.
    # Several independent lots of the same ETF can be outstanding.
    marks = prices if etf is None else {**prices, **{r["symbol"]: prices[etf] for r in events}}
    curve, fills, skipped = portfolio.simulate(
        events, marks, sessions, strategy="FROZEN_TIMING_RESEARCH", cohort=cohort,
        max_positions=cap, allocation=1.0/cap, round_trip_cost_bps=cost)
    if curve.cash.lt(-1e-6).any() or curve.active_positions.gt(cap).any() or curve.active_positions.iloc[-1]:
        raise ValueError("CASH_OR_CAPACITY")
    realized = float(fills.net_pnl.sum()) if len(fills) else 0.0
    if abs(realized - (curve.equity.iloc[-1]-100000)) > 1e-5:
        raise ValueError("LEDGER_PNL")
    return curve, fills, skipped


def fill_keys(fills):
    if not len(fills):
        return set()
    return set(map(tuple, normalize_keys(fills)[KEY].itertuples(index=False, name=None)))


def paired_blocks(a, b, block):
    x = np.log1p(a.daily_return.to_numpy())
    y = np.log1p(b.daily_return.to_numpy())
    if not np.isfinite(x).all() or not np.isfinite(y).all() or not a.index.equals(b.index):
        raise ValueError("BAD_PAIRED_INPUT")
    n = len(x)
    rng = np.random.default_rng(20261202+block)
    draws = []
    for _ in range(10):
        idx = ((rng.integers(n, size=(1000, int(np.ceil(n/block)), 1)) +
                np.arange(block)) % n).reshape(1000,-1)[:,:n]
        draws.extend(np.expm1(x[idx].sum(axis=1))-np.expm1(y[idx].sum(axis=1)))
    arr = np.asarray(draws)
    return dict(block=block, p025_p50_p975=np.quantile(arr,[.025,.5,.975]).tolist(),
                nonpositive_frequency=float((arr<=0).mean()))


def contiguous(days, sessions):
    groups, current = [], []
    for d in sessions:
        if d in days:
            current.append(d)
        elif current:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def run(prices, payload, portfolio):
    sessions = portfolio.validate_sessions(prices)
    if len(sessions)!=727 or str(sessions[-1].date())!=ASOF:
        raise ValueError("CALENDAR_COVERAGE")
    frame, event_map = candidates(payload, prices, portfolio)
    frame = frame[frame.family.eq("BEAR_LOGISTIC")]
    days = market_days(prices, sessions, portfolio)
    if len(frame)!=89 or frame.signal_date.nunique()!=35 or len(days)!=49 or not set(frame.signal_date).issubset(days):
        raise ValueError("FROZEN_BEAR_COVERAGE")
    state = portfolio.market_state(prices)
    episodes = contiguous(set(days), sessions)
    old = old_tables(payload)["regime"]
    rows, audits, paired, stress = [], [], [], []
    for cohort, exclude in (("ALL_20",set()),("EXCLUDE_HIGH_RISK",HIGH_RISK)):
        f = frame[~frame.symbol.isin(exclude)]
        lots = [event_map[(r.family,*(getattr(r,k) for k in KEY))] for r in f.itertuples(index=False)]
        date_lots = date_events(f.signal_date, sessions, state, portfolio)
        market_lots = date_events(days, sessions, state, portfolio)
        for cap in (3,5):
            for cost in (20,40,80):
                def add(name, ev, etf=None):
                    c, h, skip = simulate(ev,prices,sessions,portfolio,cohort,cap,cost,etf)
                    rows.append(dict(cohort=cohort,cap=cap,cost_bp=cost,arm=name,
                                     candidates=len(ev),signal_days=len({x["signal_date"] for x in ev}),
                                     fills=len(h),skips=skip,**portfolio.performance(c)))
                    return c,h
                base, bf = add("STOCK_LOTS",lots)
                if cap==5 and cost in (20,40):
                    audits.append(audit_original(base,bf,f"BEAR_LOGISTIC_ONLY__{cohort}__POS{cap}__COST{cost}BP",old))
                for label,ev in (("SIGNAL_LOTS",lots),("SIGNAL_DATE",date_lots),("MARKET_DATE",market_lots)):
                    for etf in ETFS:
                        c,h = add(label+"_"+etf,ev,etf)
                        if label!="SIGNAL_LOTS":
                            continue
                        if fill_keys(bf)!=fill_keys(h):
                            raise ValueError("PAIRED_FILL_KEYS_CHANGED")
                        paired.append(dict(cohort=cohort,cap=cap,cost_bp=cost,etf=etf,
                                           common_fills=len(h),stock_minus_etf=float((base.equity.iloc[-1]-c.equity.iloc[-1])/100000)))
                        if etf=="SMH":
                            drops=[]
                            for episode in episodes:
                                remaining=[r for r in lots if r["signal_date"] not in episode]
                                u,uf,_=simulate(remaining,prices,sessions,portfolio,cohort,cap,cost)
                                v,vf,_=simulate(remaining,prices,sessions,portfolio,cohort,cap,cost,etf)
                                drops.append(dict(episode_days=len(episode),stock_fills=len(uf),etf_fills=len(vf),
                                                  delta=float((u.equity.iloc[-1]-v.equity.iloc[-1])/100000)))
                            stress.append(dict(cohort=cohort,cap=cap,cost_bp=cost,
                                               bootstrap=[paired_blocks(base,c,n) for n in (5,20,60)],
                                               leave_one_gate_episode_out=drops))
    if (len(rows),len(audits),sum(x["fills"] for x in audits),len(paired),len(stress),len(episodes))!=(120,4,200,36,12,6):
        raise ValueError("REPLAY_COVERAGE")
    return dict(schema="kalman-bear-timing-v1",research_only=True,approved_live=False,
                source_finality_certified=False,new_holdout=False,production_writes=False,
                source_run_id=RUN_ID,artifact_ids=ARTIFACTS,member_digests=EXPECTED,
                sessions=len(sessions),candidate_count=len(frame),model_signal_days=35,market_gate_days=49,
                baseline_audit=audits,scenarios=rows,paired=paired,stress=stress,
                limitations=["Inspected historical sample, not prospective alpha; source/listing/PIT HOLD.",
                "Original source-symbol lot keys retain ranking and capacity; overlapping ETF lots are permitted.",
                "Independent cash ledgers share entry/exit dates and nominal friction, not exact invested dollars.",
                "Market/date arms have different signal counts and exposures; provider-row VIX lag is preserved, not certified.",
                "Historical paired bootstrap is descriptive; no future probability, no new trading rule."])


def main():
    p=argparse.ArgumentParser()
    for k in ("data","results","original-source","out"):
        p.add_argument("--"+k,required=True)
    a=p.parse_args()
    verified_directory(a.data,"data")
    payload=verified_directory(a.results,"results")
    train=load_original(a.original_source)
    import portfolio
    root=Path(a.data)/"market"
    prices={s:train.load_bars(train.market_file(root,s))[["open","close"]]
            for s in CORE+["^VIX","GLD","SMH","HYG","LQD","TLT"]}
    count=0
    for symbol,price in prices.items():
        if symbol=="^VIX":
            continue
        f=pd.read_csv(io.BytesIO(payload["research/factor_lineage/"+symbol.lower()+".csv.gz"]),compression="gzip")
        if not np.array_equal(price.index.strftime("%Y-%m-%d"), f.session) or not np.allclose(price.close,f.daily20_adjusted_close,rtol=0,atol=1e-7):
            raise ValueError("CLOSE_LINEAGE_MISMATCH")
        count+=len(f)
    if len(prices)!=26 or count!=59150:
        raise ValueError("PRICE_COVERAGE")
    r=run(prices,payload,portfolio)
    r["lineage_close_rows"]=count
    out=Path(a.out)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(r,indent=2,allow_nan=False)+"\n")
    print("FROZEN_BEAR_TIMING_RESEARCH_ONLY",len(r["scenarios"]),len(r["paired"]),len(r["baseline_audit"]))

if __name__=="__main__":
    main()
