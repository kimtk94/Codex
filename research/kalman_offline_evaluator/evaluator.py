"""Offline evaluation of already-inspected history; not a live or admission service."""
from __future__ import annotations
from dataclasses import dataclass
import hashlib,json,math
import numpy as np
import pandas as pd

UNIVERSE=tuple("SPY QQQ IWM AAPL MSFT AMZN GOOGL META NVDA AMD AVGO MU TSLA PLTR JPM XOM".split())
COSTS=(20,40,80)
MODES=("ORIGINAL","HALF_BULL","COST_VOL_BULL_FIXED60")
ASSETS=("STOCKS","SPY","QQQ","SMH")
KEY=("symbol","signal_date","entry_date","exit_date")
START_CASH=100000.
CAP=5

@dataclass(frozen=True)
class Ticket:
    symbol:str
    signal:int
    entry:int
    exit:int
    priority:float
    scale:float
    regime:str

def compile_tickets(events,calendar):
    dates=pd.DatetimeIndex(calendar)
    if not len(dates) or dates.has_duplicates or not dates.is_monotonic_increasing:
        raise ValueError("calendar")
    ix={d:i for i,d in enumerate(dates)}
    result=[];keys=set()
    for e in events:
        s,a,b=(ix[pd.Timestamp(e[k])] for k in KEY[1:])
        symbol=e["symbol"];priority=float(e["priority"]);scale=float(e.get("scale",1.));regime=e["signal_regime"]
        if symbol not in UNIVERSE or regime not in ("BULL","BEAR") or a!=s+1 or b!=s+4:
            raise ValueError("invalid ticket")
        if not math.isfinite(priority) or not math.isfinite(scale) or not 0<scale<=1:
            raise ValueError("invalid sizing/rank")
        if regime=="BEAR" and scale!=1:raise ValueError("bear size changed")
        k=(symbol,s,a,b)
        if k in keys:raise ValueError("duplicate ticket")
        keys.add(k)
        result.append(Ticket(symbol,s,a,b,priority,scale,regime))
    return tuple(sorted(result,key=lambda x:(x.entry,-x.priority,x.symbol)))

def stream_digest(tickets,calendar):
    rows=[[t.symbol,*[str(calendar[i].date()) for i in (t.signal,t.entry,t.exit)],
           t.priority.hex(),t.scale.hex(),t.regime] for t in tickets]
    return hashlib.sha256(json.dumps(rows,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def price_panel(prices,calendar):
    """Strict complete regular-session input shape; cannot establish price certification."""
    p={}
    for name in set(UNIVERSE)|set(ASSETS[1:]):
        f=prices[name]
        if not isinstance(f.index,pd.DatetimeIndex) or f.index.has_duplicates:
            raise ValueError("price index")
        m=f.reindex(calendar)[["open","close"]].to_numpy(dtype=float)
        if m.shape!=(len(calendar),2) or not np.isfinite(m).all() or (m<=0).any():
            raise ValueError("incomplete price panel: "+name)
        p[name]=m
    return p

def policy_contract(tickets,mode):
    if mode not in MODES:raise ValueError("unknown policy")
    for t in tickets:
        if t.regime=="BEAR":
            if t.scale!=1.:raise ValueError("bear sizing")
        elif mode=="ORIGINAL" and t.scale!=1.:raise ValueError("incumbent sizing")
        elif mode=="HALF_BULL" and (t.scale!=.5 or t.priority<=0):
            raise ValueError("primary threshold")
        elif mode=="COST_VOL_BULL_FIXED60" and t.priority<=.006:
            raise ValueError("fixed60 threshold")

def evaluate(tickets,calendar,marks,mode,cost,asset):
    """Independent, deterministic, cash-only evaluator. No source requests or side effects."""
    if asset not in ASSETS or cost not in COSTS:raise ValueError("fixed settings")
    policy_contract(tickets,mode)
    fee=cost/20000.
    opens={}
    for t in tickets:opens.setdefault(t.entry,[]).append(t)
    cash=START_CASH;positions={};fills=[];rows=[];skips={"already_held":0,"max_positions":0,"insufficient_cash":0}
    prev=peak=START_CASH
    def px(sym,i,j):return float(marks[sym if asset=="STOCKS" else asset][i,j])
    for i,day in enumerate(calendar):
        # Freeze pre-entry equity before processing ranked tickets.
        equity_open=cash+sum(q*px(t.symbol,i,0) for t,q,spend,ef in positions.values())
        for t in opens.get(i,()):
            if t.symbol in positions:skips["already_held"]+=1;continue
            if len(positions)>=CAP:skips["max_positions"]+=1;continue
            spend=min(equity_open/CAP*t.scale,cash)
            if spend<=START_CASH*1e-8:skips["insufficient_cash"]+=1;continue
            op=px(t.symbol,i,0);q=spend/(op*(1+fee));cash-=spend
            positions[t.symbol]=(t,q,spend,q*op*fee)
        # Close proceeds cannot finance this session's open.
        for sym,(t,q,spend,ef) in list(positions.items()):
            if t.exit!=i:continue
            cl=px(sym,i,1);sale=q*cl*(1-fee);cash+=sale
            fills.append(dict(symbol=sym,signal_date=calendar[t.signal],entry_date=calendar[t.entry],exit_date=day,
                net_pnl=sale-spend,entry_notional=spend,signal_regime=t.regime,fees=ef+q*cl*fee))
            del positions[sym]
        value=sum(q*px(t.symbol,i,1) for t,q,spend,ef in positions.values())
        eq=cash+value
        if not math.isfinite(eq) or eq<=0 or cash< -1e-6 or len(positions)>CAP:
            raise ValueError("cash/position invariant")
        peak=max(peak,eq)
        rows.append((eq,cash,value/eq,len(positions),eq/prev-1,eq/peak-1));prev=eq
    curve=pd.DataFrame(rows,index=calendar,columns=["equity","cash","gross_exposure","active_positions","daily_return","drawdown"])
    h=pd.DataFrame(fills,columns=[*KEY,"net_pnl","entry_notional","signal_regime","fees"])
    if positions or abs(float(h.net_pnl.sum())-(prev-START_CASH))>1e-5:
        raise ValueError("unsettled or PnL mismatch")
    return curve,h,skips

def metrics(c,h):
    d=c.daily_return;sd=float(d.std(ddof=1)) if len(d)>1 else 0.
    return {"total_return":float(c.equity.iloc[-1]/START_CASH-1),
        "max_close_drawdown":float(c.drawdown.min()),
        "average_gross_exposure":float(c.gross_exposure.mean()),
        "sharpe_cash_zero":float(d.mean()/sd*np.sqrt(252)) if sd>0 else None,
        "fills":len(h),"fees":float(h.fees.sum()),
        "turnover":float(h.entry_notional.sum()/c.equity.mean())}
