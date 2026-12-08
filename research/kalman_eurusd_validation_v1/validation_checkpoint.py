"""Per-day research checkpoint, offline transport only; no network or scoring."""
import datetime as dt
import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
import validation_adapter as a

MAX_MEMBER = 20_000_000
MAX_ARCHIVE = 240_000_000
MODES = {"SYNTHETIC", "PROVIDER_VALIDATION"}
NAME = re.compile(r"(?:0[5-9]|1[0-5])\.(?:bi5|json)|attempt-[0-9a-f]{64}\.json")

def sha(data):
    return hashlib.sha256(data).hexdigest()

def due_dates(now):
    if now.tzinfo is None:
        raise ValueError("NAIVE_CLOCK")
    f = a.pins()
    return [d for d in f["prospective_plan"]["dates"]["validation"]
            if now >= dt.datetime.fromisoformat(d+"T16:00:00+00:00")]

def authorize(date, mode, now):
    if mode not in MODES:
        raise ValueError("MODE")
    return a.authorize(date, "validation", now)

def validate_members(files, date, mode, start):
    if not files or len(files) > 128:
        raise ValueError("MEMBER_COUNT")
    for name, data in files.items():
        if not NAME.fullmatch(name) or len(data) > MAX_MEMBER:
            raise ValueError("MEMBER")
        if name.startswith("attempt-"):
            if name != "attempt-"+sha(data)+".json":
                raise ValueError("ATTEMPT_HASH")
            obj = json.loads(data)
            if (obj.get("date"),obj.get("mode"),obj.get("freeze_sha256")) != (date,mode,a.engine.FREEZE_SHA):
                raise ValueError("ATTEMPT_IDENTITY")
            if mode == "PROVIDER_VALIDATION" and ("synthetic_replay" in obj or obj.get("scoring") != "LOCKED"):
                raise ValueError("SCORING_BOUNDARY")
    # Preserve partial pairs as HOLD. Verify every complete pair against the source adapter.
    for h in range(5,16):
        stem = f"{h:02d}"
        raw, meta = files.get(stem+".bi5"), files.get(stem+".json")
        if raw is not None and meta is not None:
            hour = start + dt.timedelta(hours=h-5)
            rows = a.decode(raw,hour,start)
            expected = dict(hour=hour.isoformat(),source=a.url(hour),
                            role="warmup" if h<7 else "score",mode=mode,
                            sha256=sha(raw),bytes=len(raw),quotes=len(rows))
            if json.loads(meta) != expected:
                raise ValueError("PAIR_MISMATCH")

def pack(root, date, mode, now):
    start = authorize(date,mode,now)
    folder = Path(root)/mode/date
    files = {}
    for p in sorted(folder.iterdir()):
        if p.is_symlink() or not p.is_file() or not NAME.fullmatch(p.name) or p.stat().st_size > MAX_MEMBER:
            raise ValueError("MEMBER")
        files[p.name] = p.read_bytes()
    validate_members(files,date,mode,start)
    m = dict(version=1,date=date,mode=mode,freeze_sha256=a.engine.FREEZE_SHA,
             members={n:sha(b) for n,b in sorted(files.items())})
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:
        for n,b in sorted({**files,"checkpoint.json":json.dumps(m,sort_keys=True).encode()}.items()):
            z.writestr(zipfile.ZipInfo(n),b)
    data=buf.getvalue()
    if len(data)>MAX_ARCHIVE:
        raise ValueError("ARCHIVE_SIZE")
    return data,sha(data)

def restore(data, expected_sha, root, date, mode, now):
    start=authorize(date,mode,now)
    if len(data)>MAX_ARCHIVE or not re.fullmatch(r"[0-9a-f]{64}",expected_sha) or sha(data)!=expected_sha:
        raise ValueError("ARCHIVE_PIN")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        infos=z.infolist()
        names=[x.filename for x in infos]
        if len(names)>129 or len(names)!=len(set(names)) or "checkpoint.json" not in names:
            raise ValueError("ZIP_INVENTORY")
        if any((n!="checkpoint.json" and not NAME.fullmatch(n)) for n in names):
            raise ValueError("ZIP_PATH")
        if any(x.file_size>MAX_MEMBER or x.compress_type!=zipfile.ZIP_STORED or x.flag_bits&1 for x in infos) or sum(x.file_size for x in infos)>MAX_ARCHIVE:
            raise ValueError("ZIP_LIMIT")
        m=json.loads(z.read("checkpoint.json"))
        files={n:z.read(n) for n in names if n!="checkpoint.json"}
    if m != dict(version=1,date=date,mode=mode,freeze_sha256=a.engine.FREEZE_SHA,
                 members={n:sha(b) for n,b in sorted(files.items())}):
        raise ValueError("MANIFEST_MISMATCH")
    validate_members(files,date,mode,start)
    # No replace of existing session. A crash leaves a partial session for explicit HOLD.
    folder=Path(root)/mode/date
    folder.parent.mkdir(parents=True,exist_ok=True)
    folder.mkdir(exist_ok=False)
    for n,b in sorted(files.items()):
        a.atomic_new(folder/n,b)
    return len(files)
