"""Read-only proof of a historical SEC archive fallback, never operational promotion."""
import argparse
import gzip
import hashlib
import html
import io
import json
from pathlib import Path
import re
import zipfile

SID = "QQQ_2018_SEC_2020_Q3_TABLE"
KEY = "QQQ|2018-06-18"
URL = "https://www.sec.gov/Archives/edgar/data/831001/000095010320014313/dp132922_424b2-us2006361.htm"
KIND = "sec_filed_third_party_issuer_quote"
REPORT = "research/issuer_ca_primary/report.json"
BODY = "research/issuer_ca_primary/raw/qqq_2018_sec_2020_q3_table.html.gz"
OLD = (46014825695, 15204783619, "956a7a17c124e98277588c333386634ac66119952f18fcc0a2454b9cdbdd4fe6")
FAILED = (46150342795, 15265117292, "acd3853cd4bebf9ab6968f318967602909c2cb13d3de2a094617b7158e0aa788")
BODY_SHA = "93ebbbd72e4010439f625849262028a61b0060f84a7eed7dbba816c992072c4a"
TEXT_SHA = "1be4416fb30092c4a68a55bf9e7c5cb95ff4c85be8a1a9fd079bf64bb0f70f6b"
LIMIT = 6_000_000
ANCHORS = ("2018 First Quarter $174.08 $153.45", "0.37837")

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def require(condition, message):
    if not condition:
        raise ValueError(message)

def open_verified(path, expected):
    path = Path(path)
    require(0 < path.stat().st_size <= 64_000_000, "ZIP size HOLD")
    raw = path.read_bytes()
    require(digest(raw) == expected, "ZIP digest HOLD")
    z = zipfile.ZipFile(io.BytesIO(raw))
    require(len(z.namelist()) == len(set(z.namelist())), "duplicate member HOLD")
    require(sum(x.file_size for x in z.infolist()) <= 256_000_000, "ZIP expanded size HOLD")
    require(z.testzip() is None, "ZIP CRC HOLD")
    return z

def read_member(z, name):
    info = z.getinfo(name)
    require(0 < info.file_size <= LIMIT, "member size HOLD")
    return z.read(info)

def read_source(z):
    r = json.loads(read_member(z, REPORT))
    require(r["research_only"] is True and r["production_writes"] is False
            and r["strategy_promoted"] is False
            and r["source_finality_verified"] == 0
            and r["issuer_action_payments_certified"] == 0, "upstream certification boundary HOLD")
    s = r["source_results"][SID]
    require(s["source_id"] == SID and s["url"] == URL and s["source_kind"] == KIND
            and s["source_claim_independently_certified"] is False, "source identity HOLD")
    return s

def check_body(raw, historical):
    require(len(raw) == historical["body_bytes"] == 181715, "body size HOLD")
    require(digest(raw) == historical["body_sha256"] == BODY_SHA, "body digest HOLD")
    plain = raw.decode("utf-8-sig", errors="replace")
    plain = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", plain)
    plain = re.sub(r"(?s)<[^>]+>", " ", plain)
    plain = " ".join(html.unescape(plain).split()).lower()
    require(digest(plain.encode()) == historical["body_text_sha256"] == TEXT_SHA, "text digest HOLD")
    positions = [[m.start() for m in re.finditer(re.escape(a.lower()), plain)] for a in ANCHORS]
    require(all(positions), "missing anchor HOLD")
    distance = min(abs(a-b) for a in positions[0] for b in positions[1])
    require(distance <= 1800, "anchor distance HOLD")
    return distance

def audit(old_path, failed_path):
    with open_verified(old_path, OLD[2]) as old, open_verified(failed_path, FAILED[2]) as failed:
        historic, current = read_source(old), read_source(failed)
        require(current["status"] == "HTTP_403_SOURCE_HOLD" and current["body_sha256"] is None
                and current["raw_archive"] is None and current["body_bytes"] == 0
                and not current["anchor_grade_by_claim"] and BODY not in failed.namelist(),
                "current failure boundary HOLD")
        require(historic["status"] == "FETCHED_SOURCE_UNCERTIFIED"
                and historic["raw_archive"] == BODY.removeprefix("research/issuer_ca_primary/")
                and historic["anchor_grade_by_claim"].get(KEY) == "BOTH_NEARBY_ANCHORS_OBSERVED",
                "historical provenance HOLD")
        with gzip.GzipFile(fileobj=io.BytesIO(read_member(old, BODY))) as g:
            raw = g.read(LIMIT + 1)
        require(len(raw) <= LIMIT, "expanded source size HOLD")
        distance = check_body(raw, historic)
    return dict(status="ARCHIVED_SOURCE_REVERIFIED_PAYMENT_HOLD", research_only=True,
                production_writes=False, strategy_promoted=False, live_fetch=False,
                operational_recovery=False, source_id=SID, source_url=URL,
                historical_run_id=OLD[0], historical_artifact_id=OLD[1], historical_zip_sha256=OLD[2],
                failed_run_id=FAILED[0], failed_artifact_id=FAILED[1], failed_zip_sha256=FAILED[2],
                live_failure=current["status"], body_sha256=BODY_SHA, body_text_sha256=TEXT_SHA,
                body_bytes=len(raw), anchor_distance=distance, source_finality_verified=0,
                actual_payment_certified=False, independent_adjustment_factor_certified=False,
                independent_close_certified=False,
                note="Historical third-party SEC-filed quote only; no issuer payment, ex-date, price or settlement certification. No modification of either source archive.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("historical_zip")
    p.add_argument("failed_zip")
    a = p.parse_args()
    print(json.dumps(audit(a.historical_zip, a.failed_zip), indent=2, sort_keys=True))

if __name__ == "__main__":
    main()
