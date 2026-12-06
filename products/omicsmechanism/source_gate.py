"""Offline source-authorization preflight. No downloading or external ingestion."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

POLICY_PATH = Path(__file__).with_name("source_policy.json")
HEX = re.compile(r"[0-9a-f]{64}")
RIGHTS = ("commercial_allowed", "redistribution_allowed", "derivatives_allowed")
LICENSES = {"CC0-1.0", "CC-BY-4.0"}
HOSTS = {"Reactome": {"reactome.org", "download.reactome.org", "zenodo.org"},
         "GO": {"release.geneontology.org", "geneontology.org", "zenodo.org"}}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def nonempty(x):
    return isinstance(x, str) and bool(x.strip()) and x == x.strip()


def https_url(x, hosts=None):
    if not nonempty(x):
        return False
    try:
        p = urlsplit(x)
        return (p.scheme == "https" and bool(p.hostname) and p.username is None
                and p.password is None and p.port in (None, 443) and not p.fragment
                and (hosts is None or p.hostname in hosts))
    except ValueError:
        return False


def unique_json(raw):
    def pairs(items):
        result = {}
        for k, v in items:
            require(k not in result, "duplicate JSON key")
            result[k] = v
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def valid_hash(value):
    return isinstance(value, str) and HEX.fullmatch(value) is not None


def index_policy(policy):
    require(isinstance(policy, dict) and policy.get("schema_version") == 1,
            "unknown policy schema")
    require(policy.get("default") == "DENY", "policy must default to DENY")
    require(type(policy.get("external_ingestion_enabled")) is bool, "missing global gate")
    require(isinstance(policy.get("assets"), list), "invalid asset list")
    indexed = {}
    for entry in policy["assets"]:
        require(isinstance(entry, dict) and nonempty(entry.get("asset_id")), "invalid asset ID")
        aid = entry["asset_id"]
        require(aid not in indexed, "duplicate asset ID")
        indexed[aid] = entry
    return indexed


def check_record(entry):
    require(entry.get("review_status") == "APPROVED", "asset review not approved")
    source = entry.get("source")
    require(isinstance(source, str) and source in HOSTS, "unsupported source")
    for key in ("version", "asset_name", "release_doi", "attribution", "scope", "review_ref"):
        require(nonempty(entry.get(key)), "missing provenance: " + key)
    require(entry.get("license") in LICENSES, "license not allowed")
    require(all(entry.get(k) is True for k in RIGHTS), "rights not explicitly cleared")
    for key in ("download_url", "release_record", "terms_url"):
        require(https_url(entry.get(key), HOSTS[source]), "untrusted URL: " + key)
    for key in ("raw_sha256", "canonical_sha256"):
        require(valid_hash(entry.get(key)), "missing or invalid checksum: " + key)


def authorize(policy, asset_id, source, version, raw_bytes, canonical_bytes):
    """Pure check; production callers must use the repository-owned policy, never caller JSON."""
    indexed = index_policy(policy)
    require(policy["external_ingestion_enabled"] is True, "external ingestion globally disabled")
    require(isinstance(asset_id, str) and asset_id in indexed, "unknown asset")
    entry = indexed[asset_id]
    check_record(entry)
    require(source == entry["source"] and version == entry["version"], "source/version mismatch")
    require(digest(raw_bytes) == entry["raw_sha256"], "raw checksum mismatch")
    require(digest(canonical_bytes) == entry["canonical_sha256"], "canonical checksum mismatch")
    return {"asset_id": asset_id, "source": source, "version": version,
            "license": entry["license"], "release_doi": entry["release_doi"],
            "terms_url": entry["terms_url"], "attribution": entry["attribution"],
            "raw_sha256": entry["raw_sha256"], "canonical_sha256": entry["canonical_sha256"],
            "review_ref": entry["review_ref"]}


def authorize_repository_asset(asset_id, source, version, raw_bytes, canonical_bytes):
    """Repository-owned policy entry point; still not connected to ORA CLI."""
    return authorize(unique_json(POLICY_PATH.read_bytes()), asset_id, source, version,
                     raw_bytes, canonical_bytes)


def report():
    raw = POLICY_PATH.read_bytes()
    policy = unique_json(raw)
    indexed = index_policy(policy)
    return {"policy_sha256": digest(raw), "external_ingestion_enabled": policy["external_ingestion_enabled"],
            "candidate_assets": len(indexed), "approved_assets": sum(
                1 for entry in indexed.values() if entry.get("review_status") == "APPROVED"),
            "network_access": False}


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True))
