"""Validate a restored training archive before any new quote acquisition."""
import argparse
import json
from pathlib import Path
from backfill_plan import build_plan
from backfill_runner import inspect


def validate_restore(root):
    root = Path(root)
    plan = build_plan()
    if json.loads((root / "plan.json").read_text()) != plan:
        raise ValueError("restored plan mismatch")
    allowed_root = {"plan.json", "training_status.json", "train"}
    if any(p.name not in allowed_root or p.is_symlink() for p in root.iterdir()):
        raise ValueError("unexpected restored root entry")
    expected = {(r["symbol"], r["hour_utc"]): r for r in plan["rows"]
                if r["split"] == "train"}
    valid = held = 0
    train = root / "train"
    if train.exists():
        if not train.is_dir():
            raise ValueError("invalid training root")
        for parent in train.iterdir():
            if parent.is_symlink() or not parent.is_dir() or not any(
                    s == parent.name for s, _ in expected):
                raise ValueError("unexpected symbol directory")
            for entry in parent.iterdir():
                if entry.is_symlink():
                    raise ValueError("symlink in restore")
                hour = entry.name.removesuffix(".hold.json")
                row = expected.get((parent.name, hour))
                if row is None:
                    raise ValueError("unexpected restored hour")
                if entry.is_dir() and entry.name == hour:
                    files = {p.name for p in entry.iterdir()}
                    if files != {hour + ".csv", hour + ".manifest.json"} or any(
                            p.is_symlink() or not p.is_file() for p in entry.iterdir()):
                        raise ValueError("incomplete or unexpected quote pair")
                    inspect(entry / (hour + ".csv"), row)
                    valid += 1
                elif entry.is_file() and entry.name == hour + ".hold.json":
                    record = json.loads(entry.read_text())
                    if any(record.get(k) != row[k] for k in row if k != "status") or record.get("status") != "HOLD_FETCH":
                        raise ValueError("invalid hold record")
                    if (parent / hour).exists():
                        raise ValueError("conflicting quote and hold")
                    held += 1
                else:
                    raise ValueError("unexpected restored file")
    return {"reusable_uncertified": valid, "prior_hold": held,
            "pending": len(expected) - valid - held}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    a = p.parse_args()
    print("RESTORE_STATUS " + json.dumps(validate_restore(a.root), sort_keys=True))
