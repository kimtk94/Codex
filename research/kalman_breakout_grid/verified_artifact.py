"""Verify original artifact ZIP bytes before bounded, safe extraction."""
import argparse
import hashlib
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

MAX_ZIP = 128 * 1024 * 1024
MAX_UNPACKED = 512 * 1024 * 1024
MAX_ENTRIES = 5000

def verify_extract(archive, digest, destination):
    archive, destination = Path(archive), Path(destination)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("invalid expected digest")
    if archive.stat().st_size > MAX_ZIP:
        raise ValueError("archive too large")
    with archive.open("rb") as f:
        if "sha256:"+hashlib.file_digest(f,"sha256").hexdigest() != digest:
            raise ValueError("artifact ZIP digest mismatch")
    if destination.exists() or destination.is_symlink():
        raise ValueError("destination must not exist")
    with zipfile.ZipFile(archive) as z:
        entries=z.infolist()
        if (not entries or len(entries)>MAX_ENTRIES
                or sum(i.file_size for i in entries)>MAX_UNPACKED):
            raise ValueError("archive inventory limit")
        seen=set()
        for i in entries:
            name=i.filename
            path=PurePosixPath(name)
            mode=stat.S_IFMT(i.external_attr >> 16)
            if (path.is_absolute() or not path.parts or ".." in path.parts
                    or "\\" in name or ":" in name or "\x00" in name
                    or str(path) in seen or mode not in (0,stat.S_IFREG,stat.S_IFDIR)
                    or i.flag_bits & 1):
                raise ValueError("unsafe archive entry")
            seen.add(str(path))
        if z.testzip() is not None:
            raise ValueError("artifact CRC mismatch")
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            staged=Path(temp)/"verified"
            staged.mkdir()
            for i in entries:
                out=staged.joinpath(*PurePosixPath(i.filename).parts)
                if i.is_dir():
                    out.mkdir(parents=True,exist_ok=True)
                else:
                    out.parent.mkdir(parents=True,exist_ok=True)
                    with z.open(i) as src, out.open("xb") as dst:
                        shutil.copyfileobj(src,dst)
            staged.rename(destination)
    return len(entries)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo")
    p.add_argument("artifact_id",type=int)
    p.add_argument("digest")
    p.add_argument("destination",type=Path)
    a=p.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",a.repo) or a.artifact_id<=0:
        raise ValueError("invalid artifact identity")
    with tempfile.TemporaryDirectory() as temp:
        archive=Path(temp)/"artifact.zip"
        with archive.open("wb") as f:
            subprocess.run(["gh","api",f"repos/{a.repo}/actions/artifacts/{a.artifact_id}/zip"],
                           stdout=f,check=True,timeout=120)
        count=verify_extract(archive,a.digest,a.destination)
    print(f"ARTIFACT_VERIFIED id={a.artifact_id} digest={a.digest} entries={count}")

if __name__=="__main__":
    main()
