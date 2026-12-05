"""Research-only bid/ask breakout-grid baseline. No trading APIs."""
import argparse
import csv
import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

@dataclass(frozen=True)
class Tick:
    ts: float
    bid: float
    ask: float

@dataclass(frozen=True)
class Config:
    step: float
    levels: int
    units: float
    fee_per_unit_side: float
    slippage: float
    take: float
    stop: float
    max_seconds: float
    max_gap: float
    max_spread_ratio: float
    max_positions: int
    capital: float

def simulate(ticks, cfg, step_at=None, trace=None, oco=False, direction_at=None,
             exit_latency_ms=0, activation_latency_ms=0, cancel_latency_ms=0, capacity_at=None):
    """Optional exit-only latency stress: cancel pending entries at close intent,
    execute open positions on first observed quote at/after intent + delay.
    Optional placement activation and cancellation delays are separate stresses.
    Cancel acknowledgment precedes liquidation; pending entries may fill before
    acknowledgment. No exchange queue, partial fill or broker API is modeled.
    """
    if not math.isfinite(exit_latency_ms) or exit_latency_ms < 0:
        raise ValueError("invalid exit latency")
    if not all(math.isfinite(x) and x >= 0 for x in (activation_latency_ms, cancel_latency_ms)):
        raise ValueError("invalid order latency")
    if (activation_latency_ms or cancel_latency_ms) and (oco or exit_latency_ms):
        raise ValueError("combined OCO/exit latency not supported")
    if capacity_at is not None and (oco or exit_latency_ms or activation_latency_ms or cancel_latency_ms):
        raise ValueError("dynamic capacity combinations not supported")
    c = cfg
    positive = (c.step, c.units, c.take, c.stop, c.max_seconds,
                c.max_gap, c.max_spread_ratio, c.capital)
    if (not all(math.isfinite(x) and x > 0 for x in positive)
        or not all(math.isfinite(x) and x >= 0 for x in
                   (c.fee_per_unit_side, c.slippage))
        or not 1 <= c.levels <= 100
        or not 1 <= c.max_positions <= 2*c.levels):
        raise ValueError("invalid config")
    pending, positions, baskets = [], [], []
    active = False
    start = 0.
    realized = peak = dd = 0.
    peak = c.capital
    prev = None
    n = skipped = fills = 0
    max_open = 0
    basket_capacity = c.max_positions
    capacity_skips = 0
    placed_capacities = []
    placements = empty_closes = warmup_skips = spread_skips = 0
    placed_steps = []
    min_equity = c.capital
    stopped = False
    entry_details = []
    excursion = []
    placement = None
    close_intent = None
    exit_requests = []
    cancel_requests = []
    cancel_intent = None
    late_fills = 0
    activation_wait_ticks = 0

    def liquidation(t):
        return sum((side*((t.bid-c.slippage if side == 1 else
                          t.ask+c.slippage)-entry)
                    - 2*c.fee_per_unit_side)*c.units
                   for side, entry in positions)

    def mark(pnl):
        nonlocal peak, dd, min_equity
        equity = c.capital + realized + pnl
        peak = max(peak, equity)
        min_equity = min(min_equity, equity)
        dd = max(dd, (peak-equity)/peak)

    def close(t, reason):
        nonlocal realized, active, stopped, empty_closes, close_intent, cancel_intent
        pnl = liquidation(t)
        mark(pnl)
        if trace is not None:
            legs = []
            for side, entry, entry_mid, entry_quote, fill_ts in entry_details:
                exit_mid = (t.bid+t.ask)/2
                exit_quote = t.bid if side == 1 else t.ask
                gross = side*(exit_mid-entry_mid)*c.units
                spread = side*(entry_quote-entry_mid+exit_mid-exit_quote)*c.units
                slip = 2*c.slippage*c.units
                fee = 2*c.fee_per_unit_side*c.units
                net = side*(exit_quote-side*c.slippage-entry)*c.units-fee
                legs.append(dict(side=side,fill_ts=fill_ts,gross_mid=gross,spread=spread,
                                 slippage=slip,fee=fee,net=net))
            trace(dict(start=start,end=t.ts,reason=reason,pnl=pnl,legs=legs,
                       placement=placement,mfe=max(excursion+[pnl]) if legs else None,
                       mae=min(excursion+[pnl]) if legs else None))
        entry_details.clear()
        excursion.clear()
        if positions:
            realized += pnl
            baskets.append(dict(start=start, end=t.ts, pnl=pnl,
                                reason=reason, fills=len(positions)))
        else:
            empty_closes += 1
        pending.clear()
        positions.clear()
        active = False
        close_intent = None
        cancel_intent = None
        if c.capital + realized <= 0:
            stopped = True

    def request_close(t, reason):
        nonlocal close_intent, cancel_intent
        if cancel_latency_ms and pending:
            cancel_intent = (t.ts, reason)
            cancel_requests.append(dict(intent_ts=t.ts, reason=reason))
            return
        if exit_latency_ms == 0 or not positions:
            close(t,reason)
            return
        pending.clear()
        close_intent = (t.ts, reason)
        exit_requests.append(dict(intent_ts=t.ts, reason=reason))

    for t in ticks:
        if (not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask))
            or not 0 < t.bid <= t.ask
            or (prev is not None and t.ts < prev.ts)):
            raise ValueError("invalid or out-of-order tick")
        if prev is not None and t.ts-prev.ts > c.max_gap:
            # Unknown fills during missing quotes: reject the dataset.
            raise ValueError("unresolved quote gap; use verified continuous sessions")
        prev = t
        n += 1
        if stopped:
            continue
        if active:
            if close_intent is not None:
                intent_ts, reason = close_intent
                pnl = liquidation(t)
                mark(pnl)
                if trace is not None:
                    excursion.append(pnl)
                if t.ts-intent_ts+1e-9 >= exit_latency_ms/1000:
                    exit_requests[-1].update(exit_ts=t.ts, censored=False)
                    close(t,reason)
                continue
            if cancel_intent is not None:
                intent_ts, reason = cancel_intent
                if t.ts-intent_ts+1e-9 >= cancel_latency_ms/1000:
                    cancel_requests[-1].update(ack_ts=t.ts, censored=False)
                    close(t,reason)
                    continue
            # At expiry cancel pending entries before processing the quote.
            # Existing positions liquidate at the first observed quote;
            # never fabricate a price at the exact timeout boundary.
            if cancel_intent is None and t.ts-start >= c.max_seconds:
                request_close(t,"timeout")
                if cancel_intent is None:
                    continue
            if t.ts-start+1e-9 < activation_latency_ms/1000:
                activation_wait_ticks += 1
                continue
            # Only already-placed orders can execute. Gap fills use observed
            # quote, not the more favorable stop level. No liquidity guarantee.
            if oco and not positions:
                triggered = {side for side, level in pending
                             if (side == 1 and t.ask >= level) or (side == -1 and t.bid <= level)}
                if len(triggered) > 1:
                    raise ValueError("OCO simultaneous opposite triggers HOLD")
                if triggered:
                    chosen = next(iter(triggered))
                    pending[:] = [(side, level) for side, level in pending if side == chosen]
            for side, level in pending[:]:
                if (side == 1 and t.ask >= level) or (side == -1 and t.bid <= level):
                    if len(positions) >= basket_capacity:
                        break
                    entry = (max(t.ask,level)+c.slippage if side == 1
                             else min(t.bid,level)-c.slippage)
                    positions.append((side,entry))
                    if trace is not None:
                        entry_details.append((side,entry,(t.bid+t.ask)/2,
                                              max(t.ask,level) if side == 1 else min(t.bid,level),t.ts))
                    pending.remove((side,level))
                    fills += 1
                    if cancel_intent is not None:
                        late_fills += 1
            if len(positions) >= basket_capacity:
                pending.clear()
            max_open = max(max_open,len(positions))
            pnl = liquidation(t)
            if trace is not None and positions:
                excursion.append(pnl)
            mark(pnl)
            if cancel_intent is not None:
                continue
            if c.capital + realized + pnl <= 0:
                request_close(t,"equity_exhausted")
            elif pnl <= -c.stop:
                request_close(t,"stop")
            elif pnl >= c.take:
                request_close(t,"take")
            continue
        step = c.step if step_at is None else step_at(t)
        if step is None:
            warmup_skips += 1
            skipped += 1
            continue
        if not math.isfinite(step) or step <= 0:
            raise ValueError("invalid adaptive grid step")
        if (t.ask-t.bid)/step > c.max_spread_ratio:
            spread_skips += 1
            skipped += 1
            continue
        mid = (t.bid+t.ask)/2
        pending = [(side,mid+side*step*k)
                   for k in range(1,c.levels+1) for side in (1,-1)]
        if pending[0][1] <= t.ask or pending[1][1] >= t.bid:
            pending.clear()
            skipped += 1
            continue
        if direction_at is not None:
            direction = direction_at(t)
            if type(direction) is not int or direction not in (-1,0,1):
                raise ValueError("invalid grid direction")
            if direction == 0:
                pending.clear()
                skipped += 1
                continue
            pending[:] = [(side,level) for side,level in pending if side == direction]
        basket_capacity = c.max_positions if capacity_at is None else capacity_at(t)
        if type(basket_capacity) is not int or not 0 <= basket_capacity <= c.max_positions:
            raise ValueError("invalid basket capacity")
        if basket_capacity == 0:
            pending.clear()
            capacity_skips += 1
            skipped += 1
            continue
        if capacity_at is not None:
            # Freeze the cap at placement; keep at most that many levels per side.
            # Existing aggregate fill cap/cancel semantics are unchanged.
            seen = {1:0,-1:0}
            kept = []
            for order in pending:
                side = order[0]
                if seen[side] < basket_capacity:
                    kept.append(order)
                    seen[side] += 1
            pending[:] = kept
            placed_capacities.append(basket_capacity)
        start = t.ts
        if trace is not None:
            placement = dict(step=step,spread=t.ask-t.bid,mid=mid)
        active = True
        placements += 1
        placed_steps.append(step)
    if n < 2:
        raise ValueError("at least two ticks required")
    if active:
        if cancel_intent is not None:
            cancel_requests[-1].update(ack_ts=None, censored=True)
            close(prev,"cancel_latency_censored")
        elif close_intent is not None:
            exit_requests[-1].update(exit_ts=prev.ts,censored=True)
            close(prev,"latency_censored")
        else:
            close(prev,"end_of_sample")
    result = dict(status="RESEARCH_ONLY", config=asdict(c), ticks=n,
                fills=fills, max_open=max_open, skipped_ticks=skipped,
                net_pnl=realized, max_drawdown=dd, min_equity=min_equity,
                placements=placements, empty_closes=empty_closes,
                warmup_skips=warmup_skips, spread_skips=spread_skips,
                placed_steps=placed_steps,
                baskets=baskets, stopped=stopped)
    if exit_latency_ms:
        result.update(exit_latency_ms=exit_latency_ms, exit_requests=exit_requests,
                      latency_censored=sum(x['censored'] for x in exit_requests))
    if activation_latency_ms or cancel_latency_ms:
        result.update(activation_latency_ms=activation_latency_ms, cancel_latency_ms=cancel_latency_ms,
                      activation_wait_ticks=activation_wait_ticks, late_fills=late_fills,
                      cancel_requests=cancel_requests,
                      cancel_censored=sum(x["censored"] for x in cancel_requests))
    if capacity_at is not None:
        result.update(capacity_skips=capacity_skips, placed_capacities=placed_capacities)
    return result

def load_ticks(path):
    with open(path,newline="",encoding="utf-8") as f:
        for row in csv.DictReader(f):
            dt = datetime.fromisoformat(row["timestamp"].replace("Z","+00:00"))
            if dt.tzinfo is None:
                raise ValueError("timezone required")
            yield Tick(dt.timestamp(),float(row["bid"]),float(row["ask"]))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("quotes",type=Path)
    p.add_argument("--symbol",required=True)
    p.add_argument("--source",required=True)
    p.add_argument("--out",type=Path,required=True)
    for key in ("step","units","fee_per_unit_side","slippage","take","stop",
                "max_seconds","max_gap","max_spread_ratio","capital"):
        p.add_argument("--"+key.replace("_","-"),type=float,required=True)
    for key in ("levels","max_positions"):
        p.add_argument("--"+key.replace("_","-"),type=int,required=True)
    a=p.parse_args()
    cfg=Config(**{k:getattr(a,k) for k in Config.__dataclass_fields__})
    result=simulate(load_ticks(a.quotes),cfg)
    result.update(symbol=a.symbol, source=a.source,
                  input_sha256=hashlib.file_digest(a.quotes.open("rb"),"sha256").hexdigest())
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf-8")

if __name__ == "__main__":
    main()
