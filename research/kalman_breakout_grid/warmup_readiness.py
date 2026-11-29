"""Read-only training warmup readiness; never fetch, score or certify quotes."""
import argparse
import json
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
from baseline import load_ticks
from backfill_runner import inspect
from backfill_resume import validate_restore
from warmup_plan import build_warmup_plan

MAX_GAP_SECONDS = 120

def timestamp(hour):
    return datetime.strptime(hour, "%Y-%m-%dT%H").replace(tzinfo=timezone.utc).timestamp()

def split_block(parts, target_hour):
    """Require three consecutive complete UTC hours; return history and target separately."""
    start = timestamp(target_hour) - 7200
    if len(parts) != 3:
        raise ValueError("exactly three hour parts required")
    previous = None
    for i, part in enumerate(parts):
        lo = start + 3600*i
        minutes = set()
        for t in part:
            if (not all(math.isfinite(x) for x in (t.ts,t.bid,t.ask))
                    or not 0 < t.bid <= t.ask or not lo <= t.ts < lo+3600):
                raise ValueError("invalid quote or hour boundary")
            if previous is not None and not 0 <= t.ts-previous <= MAX_GAP_SECONDS:
                raise ValueError("unordered ticks or gap across hour boundary")
            previous = t.ts
            minutes.add(int((t.ts-lo)//60))
        if minutes != set(range(60)):
            raise ValueError("incomplete minute coverage")
        if part[0].ts-lo > MAX_GAP_SECONDS or lo+3600-part[-1].ts > MAX_GAP_SECONDS:
            raise ValueError("edge gap")
    return tuple(parts[0])+tuple(parts[1]), tuple(parts[2])

def pair_path(root, row):
    h = row["hour_utc"]
    return root / row["symbol"] / h / (h+".csv")

def read_pair(root, row):
    path = pair_path(root, row)
    for entry in (root, path.parent.parent, path.parent, path, path.with_suffix(".manifest.json")):
        if entry.is_symlink():
            raise ValueError("symlink forbidden")
    if not path.parent.exists():
        return None
    if not path.parent.is_dir() or {x.name for x in path.parent.iterdir()} != {path.name, path.with_suffix(".manifest.json").name}:
        raise ValueError("incomplete or unexpected quote pair")
    inspect(path, row)
    return tuple(load_ticks(path))

def report(training_root, warmup_root):
    training_root, warmup_root = Path(training_root), Path(warmup_root)
    if training_root.resolve() == warmup_root.resolve() or training_root.resolve() in warmup_root.resolve().parents or warmup_root.resolve() in training_root.resolve().parents:
        raise ValueError("separate archive roots required")
    source = validate_restore(training_root)
    plan = build_warmup_plan()
    expected = {(r["symbol"],r["hour_utc"]): r for r in plan["warmup_quotes"]}
    cache = {}
    if warmup_root.is_symlink():
        raise ValueError("symlink root")
    if warmup_root.exists():
        for symbol in warmup_root.iterdir():
            if symbol.is_symlink() or not symbol.is_dir() or symbol.name not in {s for s,_ in expected}:
                raise ValueError("unexpected warmup symbol")
            for hour in symbol.iterdir():
                key = (symbol.name,hour.name)
                if key not in expected or hour.is_symlink() or not hour.is_dir():
                    raise ValueError("unexpected warmup hour")
                cache[key] = read_pair(warmup_root,expected[key])
    rows = []
    for b in plan["blocks"]:
        s,h = b["symbol"],b["hour_utc"]
        row = dict(symbol=s,hour_utc=h,status=b["status"])
        if b["status"] != "HOLD_CALENDAR":
            target = read_pair(training_root/"train",b)
            missing = [x for x in b["warmup_hours_utc"] if (s,x) not in cache]
            row.update(target_present=target is not None, missing_warmup_hours=missing)
            if target is None or missing:
                row["status"] = "HOLD_MISSING"
            else:
                try:
                    history, scored = split_block([cache[(s,x)] for x in b["warmup_hours_utc"]]+[target],h)
                    row.update(status="READY_UNCERTIFIED",history_ticks=len(history),target_ticks=len(scored))
                except ValueError as exc:
                    row.update(status="HOLD_CONTINUITY",reason=str(exc))
        rows.append(row)
    counts = {s:sum(r["status"]==s for r in rows) for s in ("HOLD_CALENDAR","HOLD_MISSING","HOLD_CONTINUITY","READY_UNCERTIFIED")}
    return dict(status="EXPLORATORY_ONLY",source=source,counts=counts,warmup_pairs=len(cache),
                warmup_expected=len(expected),rows=rows,
                note="Readiness only. No scoring, no fills, no OOS access, no data certification.")

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("training",type=Path)
    p.add_argument("warmup",type=Path)
    p.add_argument("out",type=Path)
    a = p.parse_args()
    result = report(a.training,a.warmup)
    a.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print("WARMUP_READINESS "+json.dumps({k:v for k,v in result.items() if k!="rows"},sort_keys=True))
