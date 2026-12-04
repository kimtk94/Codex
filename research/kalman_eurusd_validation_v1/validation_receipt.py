"""Immutable per-session checkpoint receipts; transport injected, no credentials or network."""
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path
import validation_checkpoint as c

HEX=re.compile(r"[0-9a-f]{64}")
ID=re.compile(r"[A-Za-z0-9_-]{1,180}")
SCHEMA="kalman-validation-receipt-v1"

def canonical(obj):
    return (json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode()

def inspect(data,pin,date,mode,now):
    # Reuse all checkpoint verification including hour QC and mode/date lock.
    with tempfile.TemporaryDirectory() as tmp:
        c.restore(data,pin,Path(tmp),date,mode,now)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return json.loads(z.read("checkpoint.json"))["members"]

def verify_receipt(raw,expected,date,mode,now):
    c.authorize(date,mode,now)
    if not isinstance(expected,str) or not HEX.fullmatch(expected) or c.sha(raw)!=expected:
        raise ValueError("RECEIPT_PIN")
    r=json.loads(raw)
    if raw!=canonical(r) or set(r)!={"schema","date","mode","freeze_sha256","version","previous_receipt_sha256","archive_sha256","archive_bytes","archive_id","members"}:
        raise ValueError("RECEIPT_SCHEMA")
    if (r["schema"],r["date"],r["mode"],r["freeze_sha256"])!=(SCHEMA,date,mode,c.a.engine.FREEZE_SHA):
        raise ValueError("RECEIPT_IDENTITY")
    v=r["version"]; parent=r["previous_receipt_sha256"]
    if type(v) is not int or v<1 or (v==1 and parent is not None) or (v>1 and (not isinstance(parent,str) or not HEX.fullmatch(parent))):
        raise ValueError("RECEIPT_LINEAGE")
    if not isinstance(r["archive_sha256"],str) or not HEX.fullmatch(r["archive_sha256"]) or not isinstance(r["archive_id"],str) or not ID.fullmatch(r["archive_id"]):
        raise ValueError("RECEIPT_ARCHIVE")
    if type(r["archive_bytes"]) is not int or not 0<r["archive_bytes"]<=c.MAX_ARCHIVE:
        raise ValueError("RECEIPT_SIZE")
    members=r["members"]
    if not isinstance(members,dict) or not 0<len(members)<=128 or any(not c.NAME.fullmatch(n) or not isinstance(h,str) or not HEX.fullmatch(h) for n,h in members.items()):
        raise ValueError("RECEIPT_MEMBERS")
    return r

def read_archive(store,r,now):
    data=store.get(r["archive_id"])
    if len(data)!=r["archive_bytes"] or inspect(data,r["archive_sha256"],r["date"],r["mode"],now)!=r["members"]:
        raise ValueError("READBACK_MISMATCH")
    return data

def publish(store,data,date,mode,now,prior=None):
    """Create-only transport. prior=(receipt bytes, independently pinned SHA).
    Caller must separately persist and trust receipt head; this is not signing or CAS."""
    pin=c.sha(data)
    members=inspect(data,pin,date,mode,now)
    prev=None; v=1
    if prior is not None:
        raw,prev=prior
        r=verify_receipt(raw,prev,date,mode,now)
        read_archive(store,r,now)
        if any(members.get(n)!=h for n,h in r["members"].items()):
            raise ValueError("PRIOR_MEMBER_CHANGED")
        if r["archive_sha256"]==pin:
            return raw,prev
        v=r["version"]+1
    # No overwrites; content-addressed names permit orphan recovery by operator.
    archive_id=store.create(f"{date}-{mode}-{pin}.zip",data)
    if not isinstance(archive_id,str) or not ID.fullmatch(archive_id):
        raise ValueError("STORE_ID")
    r=dict(schema=SCHEMA,date=date,mode=mode,freeze_sha256=c.a.engine.FREEZE_SHA,
           version=v,previous_receipt_sha256=prev,archive_sha256=pin,
           archive_bytes=len(data),archive_id=archive_id,members=members)
    read_archive(store,r,now)
    raw=canonical(r)
    return raw,c.sha(raw)

def restore(store,raw,pin,root,date,mode,now):
    r=verify_receipt(raw,pin,date,mode,now)
    data=read_archive(store,r,now)
    return c.restore(data,r["archive_sha256"],root,date,mode,now)
