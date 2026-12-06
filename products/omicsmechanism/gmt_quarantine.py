"""Offline Reactome GMT quarantine conversion; no network or analytical approval."""
import io
import re
import stat
import zipfile
from collections import Counter
from source_adapters import require, canonical, sha

VERSION = "0.1.0"
MAX_ARCHIVE = 2 * 1024 * 1024
MAX_DECODED = 16 * 1024 * 1024
MEMBER = "ReactomePathways.gmt"
PATHWAY = re.compile(r"R-HSA-[0-9]+")
GENE_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")

def unpack(raw, expected_bytes=None):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_ARCHIVE, "archive size outside limit")
    if expected_bytes is not None:
        require(type(expected_bytes) is int and len(raw) == expected_bytes, "archive length mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            infos = z.infolist()
            require(len(infos) == 1, "expected one archive member")
            info = infos[0]
            require(info.filename == MEMBER and not info.is_dir(), "unexpected archive member")
            require(stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG), "not regular file")
            require(not info.flag_bits & 1, "encrypted archive member")
            require(info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unsupported compression")
            require(0 < info.file_size <= MAX_DECODED, "decoded size outside limit")
            with z.open(info) as f:
                decoded = f.read(MAX_DECODED + 1)
            require(len(decoded) == info.file_size and len(decoded) <= MAX_DECODED, "decoded length mismatch")
    except (zipfile.BadZipFile, RuntimeError, OSError, NotImplementedError, EOFError) as exc:
        raise ValueError("invalid ZIP: " + str(exc)) from exc
    return decoded

def convert(raw, version, expected_bytes=None):
    """Membership conversion, with namespace unresolved until independent validation."""
    require(isinstance(version,str) and version and version.strip()==version, "explicit version required")
    decoded=unpack(raw, expected_bytes)
    sets, labels, counts = {}, {}, Counter()
    for line in decoded.decode("utf-8").splitlines():
        if not line:
            counts["blank_rows"] += 1
            continue
        counts["rows"] += 1
        f = line.split("\t")
        require(len(f) >= 3 and all(x and x.strip()==x for x in f), "malformed GMT row")
        name,pid,*genes=f
        require(PATHWAY.fullmatch(pid), "not a human Reactome stable ID")
        require(pid not in sets, "duplicate pathway ID")
        require(all(GENE_TOKEN.fullmatch(g) for g in genes), "invalid gene token; review format")
        counts["input_memberships"] += len(genes)
        counts["duplicate_memberships"] += len(genes)-len(set(genes))
        sets[pid]=sorted(set(genes));labels[pid]=name
    require(sets, "no pathways")
    counts["unique_memberships"]=sum(map(len,sets.values()))
    require(counts["input_memberships"]==counts["duplicate_memberships"]+counts["unique_memberships"],
            "membership accounting failure")
    obj={"source":"Reactome","version":version,"species":"Homo sapiens",
         "id_namespace":"Reactome_gene_name_UNVERIFIED","authorization":"NOT_AUTHORIZED",
         "gene_sets":sets,"labels":labels}
    manifest={"adapter_version":VERSION,"archive_member":MEMBER,"archive_bytes":len(raw),
              "decoded_bytes":len(decoded),"raw_sha256":sha(raw),"decoded_sha256":sha(decoded),
              "canonical_sha256":sha(canonical(obj)),"counts":dict(sorted(counts.items())),
              "pathways":len(sets),"unique_gene_tokens":len(set().union(*(set(v) for v in sets.values()))),
              "namespace_status":"UNVERIFIED_NO_ALIAS_MAPPING","analysis_authorization":"DENY"}
    return obj,manifest
